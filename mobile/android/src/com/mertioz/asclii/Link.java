package com.mertioz.asclii;

import android.content.Context;
import android.content.pm.PackageManager;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Build;
import android.os.SystemClock;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Log;
import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.Arrays;
import java.util.Collections;
import java.util.Date;
import java.util.concurrent.*;
import javax.net.ssl.*;
import javax.security.auth.x500.X500Principal;
import org.java_websocket.client.WebSocketClient;
import org.java_websocket.handshake.ServerHandshake;
import org.json.JSONObject;

/** Local discovery first. The Internet relay forwards exactly the same TLS records. */
final class Link {
    interface Listener {
        void receive(Link source, JSONObject message);
        void status(Link source, String status);
    }
    static final String LAN = "android.permission.ACCESS_LOCAL_NETWORK";
    private static final String ALIAS = "asclii-phone-v2";
    private final Context context;
    private final Listener listener;
    private final int mode;
    private final NsdManager nsd;
    private final ExecutorService writer = Executors.newSingleThreadExecutor();
    private volatile boolean stopped;
    private volatile SSLServerSocket server;
    private volatile SSLSocket peer;
    private volatile Relay relay;
    private volatile long lastRead;
    private volatile NsdManager.RegistrationListener registration;
    private byte[] pc;
    private String relayHost, token, instance;

    Link(Context ctx, Listener listener, int mode) {
        this.context = ctx.getApplicationContext();
        this.listener = listener;
        this.mode = mode;
        nsd = context.getSystemService(NsdManager.class);
    }

    private void background(Runnable task) {
        Thread t = new Thread(task, "ASCLII-link");
        t.setDaemon(true);
        t.start();
    }

    private static void close(Closeable c) {
        try {
            if (c != null)
                c.close();
        } catch (IOException ignored) {
        }
    }

    private SSLContext identity() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (!ks.containsAlias(ALIAS)) {
            KeyPairGenerator gen = KeyPairGenerator.getInstance("EC", "AndroidKeyStore");
            gen.initialize(new KeyGenParameterSpec
                    .Builder(ALIAS, KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256,
                        KeyProperties.DIGEST_SHA384, KeyProperties.DIGEST_SHA512)
                    .setCertificateSubject(new X500Principal("CN=ASCLII Mobile"))
                    .setCertificateNotBefore(new Date(System.currentTimeMillis() - 86400000L))
                    .setCertificateNotAfter(new Date(System.currentTimeMillis() + 315360000000L))
                    .build());
            gen.generateKeyPair();
        }
        byte[] der = ks.getCertificate(ALIAS).getEncoded();
        File transfer = context.getExternalFilesDir(null);
        if (transfer == null)
            throw new IOException("Stockage inaccessible");
        Files.write(new File(transfer, "phone.der").toPath(), der);
        File config = new File(context.getFilesDir(), "pair.json");
        File incoming = new File(transfer, "pair.json");
        if (incoming.isFile()) {
            byte[] data = Files.readAllBytes(incoming.toPath());
            new JSONObject(new String(data, StandardCharsets.UTF_8));
            if (!config.exists())
                Files.write(config.toPath(), data);
            Files.delete(incoming.toPath());
        }
        if (!config.isFile())
            throw new FileNotFoundException();
        JSONObject setup =
            new JSONObject(new String(Files.readAllBytes(config.toPath()), StandardCharsets.UTF_8));
        pc = android.util.Base64.decode(setup.getString("pc"), android.util.Base64.DEFAULT);
        relayHost = setup.getString("relay");
        token = setup.getString("token");
        if (!relayHost.matches("[a-z0-9-]+[.][a-z0-9-]+[.]workers[.]dev") || !token.matches("[a-f0-9]{64}"))
            throw new IOException("Appairage invalide");
        StringBuilder suffix = new StringBuilder("asclii-");
        for (byte b : Arrays.copyOf(MessageDigest.getInstance("SHA-256").digest(pc), 8))
            suffix.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
        instance = suffix.toString();

        PrivateKey privateKey = (PrivateKey) ks.getKey(ALIAS, null);
        X509Certificate leaf = (X509Certificate) ks.getCertificate(ALIAS);
        X509ExtendedKeyManager keys = new X509ExtendedKeyManager() {
            public String[] getClientAliases(String t, Principal[] p) {
                return null;
            }
            public String chooseClientAlias(String[] t, Principal[] p, Socket s) {
                return null;
            }
            public String[] getServerAliases(String t, Principal[] p) {
                return "EC".equals(t) ? new String[] {ALIAS} : null;
            }
            public String chooseServerAlias(String t, Principal[] p, Socket s) {
                return "EC".equals(t) ? ALIAS : null;
            }
            public String chooseEngineServerAlias(String t, Principal[] p, SSLEngine s) {
                return chooseServerAlias(t, p, null);
            }
            public X509Certificate[] getCertificateChain(String alias) {
                return new X509Certificate[] {leaf};
            }
            public PrivateKey getPrivateKey(String alias) {
                return privateKey;
            }
        };
        X509TrustManager pinned = new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers() {
                return new X509Certificate[0];
            }
            public void checkClientTrusted(X509Certificate[] chain, String type) throws CertificateException {
                if (chain == null || chain.length == 0 || !MessageDigest.isEqual(pc, chain[0].getEncoded()))
                    throw new CertificateException("Ordinateur non associé");
                chain[0].checkValidity();
            }
            public void checkServerTrusted(X509Certificate[] chain, String type) throws CertificateException {
                throw new CertificateException("Rôle incorrect");
            }
        };
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(new KeyManager[] {keys}, new TrustManager[] {pinned}, null);
        return ssl;
    }

    private synchronized void register(int port) {
        if (stopped)
            return;
        NsdServiceInfo info = new NsdServiceInfo();
        info.setServiceName(instance);
        info.setServiceType("_asclii._tcp.");
        info.setPort(port);
        registration = new NsdManager.RegistrationListener() {
            public void onServiceRegistered(NsdServiceInfo s) {}
            public void onServiceUnregistered(NsdServiceInfo s) {}
            public void onRegistrationFailed(NsdServiceInfo s, int code) {
                log("NSD " + code);
                if (mode == 1)
                    status("Connexion impossible");
            }
            public void onUnregistrationFailed(NsdServiceInfo s, int code) {}
        };
        nsd.registerService(info, NsdManager.PROTOCOL_DNS_SD, registration);
    }
    private void log(String s) {
        Log.i("AscliiLink", s);
    }
    private void sleep(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException ignored) {
        }
    }
    private void status(String s) {
        if (!stopped)
            listener.status(this, s);
    }

    void start() {
        background(() -> {
            try {
                SSLContext tls = identity();
                boolean lan = mode != 2
                    && (Build.VERSION.SDK_INT < 37
                        || context.checkSelfPermission(LAN) == PackageManager.PERMISSION_GRANTED);
                if (!lan && mode == 1) {
                    status("Autorise le réseau local");
                    return;
                }
                if (stopped)
                    return;
                server = (SSLServerSocket) tls.getServerSocketFactory().createServerSocket(
                    0, 5, lan ? null : InetAddress.getByName("127.0.0.1"));
                server.setEnabledProtocols(new String[] {"TLSv1.3"});
                server.setNeedClientAuth(true);
                if (stopped) {
                    close(server);
                    return;
                }
                if (lan) {
                    status("Recherche du PC…");
                    try {
                        register(server.getLocalPort());
                    } catch (RuntimeException e) {
                        log("NSD indisponible");
                        if (mode == 1)
                            throw e;
                    }
                }
                if (mode != 1)
                    background(() -> connectRelay(lan ? 3500 : 0));
                while (!stopped) {
                    SSLSocket socket = (SSLSocket) server.accept();
                    try (socket) {
                        socket.setSoTimeout(7000);
                        socket.setTcpNoDelay(true);
                        socket.startHandshake();
                        if (stopped)
                            return;
                        socket.setSoTimeout(0);
                        lastRead = SystemClock.elapsedRealtime();
                        peer = socket;
                        DataInputStream input =
                            new DataInputStream(new BufferedInputStream(socket.getInputStream()));
                        while (!stopped) {
                            int n = input.readInt();
                            if (n < 1 || n > 4000000)
                                throw new IOException("Taille");
                            byte[] bytes = new byte[n];
                            input.readFully(bytes);
                            lastRead = SystemClock.elapsedRealtime();
                            listener.receive(this, new JSONObject(new String(bytes, StandardCharsets.UTF_8)));
                        }
                    } catch (Exception e) {
                        if (!stopped)
                            log("Socket " + e.getClass().getSimpleName());
                    } finally {
                        if (peer == socket) {
                            peer = null;
                            status("Reconnexion…");
                            break;
                        }
                    }
                }
            } catch (FileNotFoundException e) {
                status("Appairage sur le PC…");
            } catch (Exception e) {
                if (!stopped) {
                    log("Initialisation " + e.getClass().getSimpleName());
                    status("Connexion impossible");
                }
            }
        });
    }

    private void connectRelay(int wait) {
        sleep(wait);
        int retry = 1500;
        while (!stopped && peer == null) {
            status("Connexion au relais…");
            try {
                Relay r = new Relay();
                relay = r;
                r.setConnectionLostTimeout(35);
                r.connectBlocking(12, TimeUnit.SECONDS);
                if (stopped) {
                    r.shutdown();
                    return;
                }
                long until = SystemClock.elapsedRealtime() + 18000;
                while (!stopped && r.isOpen()) {
                    if (peer == null && SystemClock.elapsedRealtime() > until)
                        break;
                    sleep(500);
                }
                r.shutdown();
            } catch (Exception e) {
                log("Relais " + e.getClass().getSimpleName());
            }
            if (!stopped && peer == null) {
                status("PC indisponible");
                sleep(retry);
                retry = Math.min(retry * 2, 20000);
            }
        }
    }

    private final class Relay extends WebSocketClient {
        private volatile Socket bridge;
        Relay() {
            super(URI.create("wss://" + relayHost + "/phone"),
                Collections.singletonMap("Authorization", "Bearer " + token));
        }
        public void onOpen(ServerHandshake handshake) {
            if (stopped)
                shutdown();
        }
        public void onMessage(String text) {
            if (!"ready".equals(text) || bridge != null || peer != null || stopped) {
                shutdown();
                return;
            }
            try {
                bridge = new Socket("127.0.0.1", server.getLocalPort());
                bridge.setTcpNoDelay(true);
                background(() -> {
                    try {
                        InputStream tls = bridge.getInputStream();
                        byte[] buffer = new byte[32768];
                        int n;
                        while (!stopped && (n = tls.read(buffer)) > 0) send(Arrays.copyOf(buffer, n));
                    } catch (Exception ignored) {
                    } finally {
                        shutdown();
                    }
                });
            } catch (IOException e) {
                shutdown();
            }
        }
        public void onMessage(ByteBuffer buf) {
            if (bridge == null || buf.remaining() > 65536) {
                shutdown();
                return;
            }
            try {
                byte[] chunk = new byte[buf.remaining()];
                buf.get(chunk);
                bridge.getOutputStream().write(chunk);
            } catch (IOException e) {
                shutdown();
            }
        }
        public void onClose(int code, String reason, boolean remote) {
            Link.close(bridge);
        }
        public void onError(Exception e) {
            log("WebSocket " + e.getClass().getSimpleName());
        }
        void shutdown() {
            Link.close(bridge);
            close();
        }
    }

    boolean send(JSONObject message) {
        SSLSocket current = peer;
        if (current == null || stopped || current.isClosed() || stale())
            return false;
        writer.execute(() -> {
            try {
                byte[] data = message.toString().getBytes(StandardCharsets.UTF_8);
                DataOutputStream out = new DataOutputStream(current.getOutputStream());
                out.writeInt(data.length);
                out.write(data);
                out.flush();
            } catch (IOException e) {
                close(current);
            }
        });
        return true;
    }

    boolean stale() {
        return peer != null && SystemClock.elapsedRealtime() - lastRead > 50000;
    }

    synchronized void stop() {
        stopped = true;
        writer.shutdownNow();
        if (registration != null)
            try {
                nsd.unregisterService(registration);
            } catch (RuntimeException ignored) {
            }
        background(() -> {
            close(server);
            close(peer);
            if (relay != null)
                relay.shutdown();
        });
    }
}
