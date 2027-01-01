package com.mertioz.asclii;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.text.*;
import android.util.Base64;
import android.view.*;
import android.view.inputmethod.*;
import android.widget.*;
import java.io.IOException;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.Locale;
import java.util.function.Consumer;
import org.json.*;

/** Écran unique, sans stockage de la transcription ni des clés des fournisseurs. */
public final class MainActivity extends Activity implements Link.Listener {
    static final int MATCH = -1, WRAP = -2;
    static final int PAPER = 0xff0a090d, FG = 0xfff1edf1, DIM = 0xffaaa4b0, PANEL = 0xff1a171e;
    private final Handler main = new Handler(Looper.getMainLooper());
    private int accent = 0xffff788b;
    private Link link;
    private boolean running, online, busy, preview;
    private boolean nativePersistent, continuous, eligible, continuousTask;
    private String deadline = "", task = "", phase = "tool";
    private JSONObject viewState = new JSONObject(), motifs = new JSONObject();
    private String submitted = "";
    private Dialog question;
    private String selected = "", homeArt = "fleur", transport = "", pc = "";
    private int mode;
    private JSONArray commands = new JSONArray();
    private LinearLayout root, feed, composer;
    private FrameLayout body;
    private TextView heading, status, folder, model, effort, agent, progress, stream;
    private EditText input;
    private ScrollView scroll;
    private Bloom bloom;
    private Mark send, history, plus;
    private Dialog sheet;
    private long idleAt;

    int dp(int n) {
        return Math.round(getResources().getDisplayMetrics().density * n);
    }
    LinearLayout box(int axis) {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(axis);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }
    TextView label(String s, int size, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setGravity(Gravity.CENTER_VERTICAL);
        t.setIncludeFontPadding(false);
        return t;
    }
    void pad(View v, int x, int y) {
        v.setPadding(dp(x), dp(y), dp(x), dp(y));
    }
    void one(TextView t) {
        t.setSingleLine(true);
        t.setEllipsize(TextUtils.TruncateAt.END);
    }
    GradientDrawable shape(int color, int radius) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(dp(radius));
        return bg;
    }
    LinearLayout.LayoutParams lp(int w, int h, float weight) {
        return new LinearLayout.LayoutParams(w < 0 ? w : dp(w), h < 0 ? h : dp(h), weight);
    }
    Mark mark(String kind, String label, Runnable task) {
        Mark m = new Mark(this, kind, label, FG);
        m.setOnClickListener(v -> task.run());
        return m;
    }
    void watch(EditText field, Consumer<String> listener) {
        field.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            public void onTextChanged(CharSequence s, int start, int before, int count) {}
            public void afterTextChanged(Editable s) {
                listener.accept(s.toString());
            }
        });
    }
    EditText field(String hint) {
        EditText e = new EditText(this);
        e.setTextColor(FG);
        e.setTextSize(16);
        e.setHint(hint);
        e.setHintTextColor(0xff928c97);
        e.setBackground(null);
        e.setPadding(0, 0, 0, 0);
        e.setGravity(Gravity.CENTER_VERTICAL);
        e.setImeOptions(EditorInfo.IME_ACTION_SEND | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        e.setSaveEnabled(false);
        return e;
    }
    @Override
    public void onCreate(Bundle b) {
        super.onCreate(b);
        mode = getPreferences(0).getInt("mode", 0);
        selected = getPreferences(0).getString("session", "");
        if (Build.VERSION.SDK_INT >= 33)
            setRecentsScreenshotEnabled(false);
        getWindow().setDecorFitsSystemWindows(false);
        root = box(LinearLayout.VERTICAL);
        root.setBackgroundColor(PAPER);
        root.setOnApplyWindowInsetsListener((v, i) -> {
            Insets inset = i.getInsets(
                WindowInsets.Type.systemBars() | WindowInsets.Type.ime() | WindowInsets.Type.displayCutout());
            v.setPadding(inset.left, inset.top, inset.right, inset.bottom + dp(10));
            return WindowInsets.CONSUMED;
        });
        LinearLayout bar = box(LinearLayout.HORIZONTAL);
        pad(bar, 8, 2);
        history = mark("history", "Conversations", () -> command("/sessions all"));
        bar.addView(history, lp(48, 48, 0));
        LinearLayout title = box(LinearLayout.VERTICAL);
        heading = label("ASCLII", 17, FG);
        heading.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        one(heading);
        status = label("Connexion…", 12, DIM);
        one(status);
        title.addView(heading, lp(MATCH, 25, 0));
        title.addView(status, lp(MATCH, 20, 0));
        pad(title, 6, 0);
        title.setOnClickListener(v -> settings());
        bar.addView(title, lp(0, 52, 1));
        plus = mark("plus", "Nouvelle conversation", () -> command("/new"));
        bar.addView(plus, lp(46, 48, 0));
        bar.addView(mark("controls", "Options", this::settings), lp(46, 48, 0));
        root.addView(bar, lp(MATCH, 64, 0));

        body = new FrameLayout(this);
        bloom = new Bloom(this);
        body.addView(bloom, new FrameLayout.LayoutParams(MATCH, MATCH));
        scroll = new ScrollView(this);
        scroll.setClipToPadding(false);
        pad(scroll, 19, 10);
        feed = box(LinearLayout.VERTICAL);
        feed.setGravity(Gravity.TOP);
        scroll.addView(feed, new ScrollView.LayoutParams(MATCH, WRAP));
        body.addView(scroll, new FrameLayout.LayoutParams(MATCH, MATCH));
        root.addView(body, lp(MATCH, 0, 1));

        progress = label("", 12, accent);
        progress.setOnClickListener(v -> {
            if (continuousTask)
                continuousMenu();
        });
        pad(progress, 20, 7);
        one(progress);
        progress.setVisibility(View.GONE);
        root.addView(progress, lp(MATCH, WRAP, 0));
        LinearLayout project = box(LinearLayout.HORIZONTAL);
        pad(project, 14, 0);
        Mark icon = mark("folder", "Changer de dossier", this::changeFolder);
        icon.tint(DIM);
        project.addView(icon, lp(32, 40, 0));
        folder = label("Projet du PC", 13, DIM);
        one(folder);
        folder.setTypeface(Typeface.MONOSPACE);
        folder.setOnClickListener(v -> changeFolder());
        project.addView(folder, lp(0, 40, 1));
        effort = label("auto", 13, DIM);
        effort.setTypeface(Typeface.MONOSPACE);
        effort.setContentDescription("Effort de raisonnement");
        pad(effort, 8, 0);
        effort.setOnClickListener(v -> {
            if (continuousTask)
                continuousMenu();
            else
                command("/effort");
        });
        project.addView(effort, lp(WRAP, 40, 0));
        agent = label("code", 13, DIM);
        agent.setTypeface(Typeface.MONOSPACE);
        pad(agent, 8, 0);
        agent.setOnClickListener(v -> command("/agent"));
        project.addView(agent, lp(WRAP, 40, 0));
        root.addView(project, lp(MATCH, 40, 0));

        composer = box(LinearLayout.HORIZONTAL);
        pad(composer, 6, 6);
        GradientDrawable outline = shape(PANEL, 22);
        outline.setStroke(dp(1), 0xff302a33);
        composer.setBackground(outline);
        Mark slash = mark("slash", "Commandes", this::commands);
        slash.tint(0xffff8597);
        composer.addView(slash, lp(41, 44, 0));
        input = field("Décris ta tâche…");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE
            | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        input.setMaxLines(5);
        input.setMinHeight(dp(44));
        pad(input, 2, 6);
        input.setOnEditorActionListener((v, action, event) -> {
            if (action == EditorInfo.IME_ACTION_SEND
                || event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER && !event.isShiftPressed()
                    && event.getAction() == KeyEvent.ACTION_DOWN) {
                submit();
                return true;
            }
            return false;
        });
        composer.addView(input, lp(0, WRAP, 1));
        send = mark("send", "Envoyer", this::submit);
        send.tint(PAPER);
        composer.addView(send, lp(42, 42, 0));
        LinearLayout.LayoutParams clp = lp(MATCH, WRAP, 0);
        clp.setMargins(dp(14), 0, dp(14), 0);
        root.addView(composer, clp);
        model = label("Modèles  ⌄", 13, DIM);
        model.setGravity(Gravity.CENTER);
        one(model);
        model.setOnClickListener(v -> command("/models"));
        root.addView(model, lp(MATCH, 42, 0));
        watch(input, s -> update());
        setContentView(root);
        update();
        if (Build.VERSION.SDK_INT >= 37 && checkSelfPermission(Link.LAN) != PackageManager.PERMISSION_GRANTED
            && !getPreferences(0).getBoolean("asked", false)) {
            getPreferences(0).edit().putBoolean("asked", true).apply();
            requestPermissions(new String[] {Link.LAN}, 1);
        }
    }

    void update() {
        boolean enabled = online && !busy;
        send.setBackground(shape(enabled && input.length() > 0 ? accent : 0xff5d535c, 30));
        for (View v : new View[] {send, plus, history, model, agent, effort}) v.setEnabled(enabled);
        effort.setEnabled(enabled || (online && continuousTask));
        send.setAlpha(enabled ? 1f : .6f);
        bloom.setAlpha(preview || feed.getChildCount() == 0 ? 1f : .11f);
        if (!preview)
            bloom.show(busy ? motifs.optString(phase, phase.equals("think") ? "saturne" :
                phase.equals("speak") ? "onde" : "cristal") : homeArt);
    }
    void keyboard(EditText text) {
        text.requestFocus();
        text.post(()
                      -> getSystemService(InputMethodManager.class)
                          .showSoftInput(text, InputMethodManager.SHOW_IMPLICIT));
    }
    void hideKeyboard() {
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(input.getWindowToken(), 0);
    }
    void changeFolder() {
        if (!online || busy)
            return;
        prompt("Dossier sur le PC", "~/", false, value -> {
            if (!value.isEmpty())
                command("/cd " + value);
        });
    }
    void submit() {
        String s = input.getText().toString().trim();
        if (s.isEmpty() || !online || busy)
            return;
        if (s.getBytes(java.nio.charset.StandardCharsets.UTF_8).length > 150000) {
            Toast.makeText(this, "Message trop long pour le téléphone", Toast.LENGTH_SHORT).show();
            return;
        }
        if (command(s)) {
            submitted = s;
            input.setText("");
        }
    }
    boolean command(String s) {
        if (!online || busy)
            return false;
        if (!send("run", "text", s, "id", selected, "task", task,
                "revision", viewState.optLong("revision"), "model", viewState.optString("model"),
                "effort", viewState.optString("effort"), "permission", viewState.optString("permission"))) {
            reconnect();
            return false;
        }
        if (preview)
            bloom.performClick();
        idleAt = SystemClock.elapsedRealtime();
        hideKeyboard();
        busy = true;
        phase = "tool";
        if (!s.startsWith("/") || s.startsWith("//"))
            line("user", s);
        progress.setText("En cours…");
        progress.setVisibility(View.VISIBLE);
        update();
        return true;
    }
    boolean send(String type, Object... fields) {
        if (link == null)
            return false;
        try {
            JSONObject obj = new JSONObject().put("type", type);
            for (int i = 0; i < fields.length; i += 2) obj.put(fields[i].toString(), fields[i + 1]);
            return link.send(obj);
        } catch (JSONException ignored) {
            return false;
        }
    }
    void restoreInput() {
        if (!submitted.isEmpty() && input.length() == 0) {
            input.setText(submitted);
            input.setSelection(input.length());
        }
        submitted = "";
    }
    void endQuestion() {
        if (question != null)
            question.dismiss();
        question = null;
    }
    void reconnect() {
        if (!running)
            return;
        endQuestion();
        if (link != null)
            link.stop();
        online = false;
        busy = false;
        if (sheet != null)
            sheet.dismiss();
        progress.setVisibility(View.GONE);
        status.setText("Connexion…");
        status.setTextColor(DIM);
        link = new Link(this, this, mode);
        link.start();
        update();
    }
    private final Runnable tick = new Runnable() {
        public void run() {
            if (!running)
                return;
            if (online) {
                if (link.stale())
                    reconnect();
                else
                    send("sync");
                if (!preview && !busy && sheet == null && SystemClock.elapsedRealtime() - idleAt > 600000)
                    demo();
            }
            main.postDelayed(this, 8000);
        }
    };
    @Override
    public void onUserInteraction() {
        idleAt = SystemClock.elapsedRealtime();
    }
    @Override
    public void onStart() {
        super.onStart();
        running = true;
        idleAt = SystemClock.elapsedRealtime();
        reconnect();
        main.postDelayed(tick, 8000);
    }
    @Override
    public void onStop() {
        running = false;
        main.removeCallbacksAndMessages(null);
        endQuestion();
        if (link != null)
            link.stop();
        link = null;
        if (sheet != null)
            sheet.dismiss();
        super.onStop();
    }
    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] grants) {
        super.onRequestPermissionsResult(code, names, grants);
        if (code == 1 && running)
            reconnect();
    }
    public void status(Link source, String message) {
        main.post(() -> {
            if (source != link || !running)
                return;
            if (online && !message.equals("Reconnexion…") && !message.equals("Connexion impossible"))
                return;
            status.setText(message);
            status.setTextColor(DIM);
            if (message.equals("Reconnexion…") || message.equals("Connexion impossible")) {
                endQuestion();
                online = false;
                busy = false;
                update();
                main.postDelayed(() -> {
                    if (source == link)
                        reconnect();
                }, 2000);
            }
        });
    }
    public void receive(Link source, JSONObject obj) {
        main.post(() -> {
            if (source == link && running)
                handle(obj);
        });
    }
    void state(JSONObject obj) {
        viewState = obj;
        task = obj.optString("task");
        nativePersistent = obj.optBoolean("native_persistent");
        eligible = obj.optBoolean("continu_eligible");
        continuous = obj.optBoolean("continu");
        continuousTask = obj.optBoolean("continu_task");
        deadline = obj.optString("deadline");
        String id = obj.optString("id");
        selected = id;
        if (!obj.optString("type").equals("hello") || !id.isEmpty())
            getPreferences(0).edit().putString("session", id).apply();
        String name = obj.optString("name");
        heading.setText(name.equals("Nouvelle session") ? "ASCLII" : name);
        String permission = obj.optString("permission", "ask");
        status.setText("●  " + permission + "  ·  " + transport + "  ·  " + pc);
        status.setTextColor("full".equals(permission) ? 0xffff9877 : 0xff91ccb2);
        folder.setText(obj.optString("folder"));
        folder.setContentDescription(obj.optString("cwd"));
        effort.setText(obj.optString("effort", "auto") + " ⌄");
        agent.setText(obj.optString("agent") + " ⌄");
        model.setText(obj.optString("model")
                          .replace("vercel/", "")
                          .replace("deepseek-", "DeepSeek ")
                          .replace("-flash", " Flash")
            + "   ⌄");
        accent = Color.parseColor(obj.optString("accent", "#ff788b"));
        root.setBackgroundColor(Color.parseColor(obj.optString("background", "#0a090d")));
        homeArt = obj.optString("motif", "fleur");
        if (obj.optJSONObject("motifs") != null)
            motifs = obj.optJSONObject("motifs");
        bloom.colors(obj.optJSONArray("ramp"), obj.optString("motion"));
        String draft = obj.optString("draft");
        if (!draft.isEmpty() && input.length() == 0) {
            input.setText(draft);
            input.setSelection(input.length());
            keyboard(input);
        }
        input.setHint(obj.optBoolean("pending") ? "/continue ou /cancel"
                : obj.optBoolean("connected")   ? "Décris ta tâche…"
                                                : "/connect pour ajouter une clé");
        update();
    }
    void handle(JSONObject o) {
        String type = o.optString("type"), text = o.optString("text");
        switch (type) {
            case "hello":
                online = true;
                busy = false;
                pc = o.optString("pc");
                transport = o.optString("transport");
                commands = o.optJSONArray("commands");
                String resume = o.optString("recover");
                if (resume.isEmpty())
                    resume = getPreferences(0).getString("session", selected);
                feed.removeAllViews();
                stream = null;
                state(o);
                if (o.optBoolean("busy")) {
                    busy = true;
                    progress.setVisibility(View.VISIBLE);
                    progress.setText("Tâche en cours sur le PC…");
                    update();
                } else if (!resume.isEmpty()) {
                    selected = resume;
                    getPreferences(0).edit().putString("session", selected).apply();
                    busy = true;
                    update();
                    if (!send("reopen", "id", resume))
                        reconnect();
                }
                break;
            case "state":
                state(o);
                break;
            case "history":
                loadHistory(o);
                break;
            case "rejected":
                restoreInput();
                break;
            case "working":
                if (!o.optString("id").isEmpty()) {
                    selected = o.optString("id");
                    getPreferences(0).edit().putString("session", selected).apply();
                }
                progress.setVisibility(View.VISIBLE);
                if (!o.optString("deadline").isEmpty()) {
                    continuousTask = true;
                    task = o.optString("task");
                    deadline = o.optString("deadline");
                }
                progress.setText(continuousTask ? "Ⅱ   Continu · " + text : text);
                phase = o.optString("phase", "think");
                update();
                break;
            case "preview":
                progress.setText(text);
                break;
            case "delta":
                if (stream == null) {
                    phase = "speak";
                    update();
                    stream = message("answer", "");
                    feed.addView(stream);
                }
                stream.append(text);
                bottom();
                break;
            case "line":
                String kind = o.optString("kind");
                if ("error".equals(kind) && !text.isEmpty())
                    progress.setVisibility(View.GONE);
                if ("answer".equals(kind) && stream != null) {
                    stream.setText(text);
                    stream = null;
                    bottom();
                } else
                    line(kind, text);
                break;
            case "table":
                JSONArray rows = o.optJSONArray("rows");
                StringBuilder table = new StringBuilder();
                for (int i = -1; rows != null && i < rows.length(); i++) {
                    JSONArray row = i == -1 ? o.optJSONArray("headers") : rows.optJSONArray(i);
                    if (row == null)
                        continue;
                    for (int j = 0; j < row.length(); j++)
                        table.append(j == 0 ? "" : "  ·  ").append(row.optString(j));
                    table.append("\n");
                }
                line("table", table.toString().trim());
                break;
            case "key_archive":
                saveArchive(o.optString("name"), o.optString("payload"));
                break;
            case "prompt":
                endQuestion();
                if (sheet != null)
                    sheet.dismiss();
                reply(o);
                question = sheet;
                break;
            case "demo":
                demo();
                break;
            case "ready":
                endQuestion();
                submitted = "";
                busy = false;
                stream = null;
                progress.setVisibility(View.GONE);
                update();
                if (o.optBoolean("closed"))
                    finish();
                break;
        }
    }
    TextView message(String kind, String value) {
        boolean user = kind.equals("user"), answer = kind.equals("answer"),
                warning = kind.equals("error") || kind.equals("warning");
        int color = user        ? accent
            : warning           ? 0xffffa16c
            : answer            ? FG
            : kind.equals("ok") ? 0xff94d8b8
                                : 0xffc7c1ce;
        TextView view = label(user ? "❯ " + value : value, answer || user ? 16 : 13, color);
        if (!answer)
            view.setTypeface(Typeface.MONOSPACE);
        view.setTextIsSelectable(true);
        view.setLineSpacing(dp(3), 1f);
        pad(view, 1, answer || user ? 10 : 5);
        return view;
    }
    void bottom() {
        scroll.post(() -> scroll.fullScroll(View.FOCUS_DOWN));
    }
    void line(String kind, String value) {
        if (value.isEmpty())
            return;
        feed.addView(message(kind, value), lp(MATCH, WRAP, 0));
        if (feed.getChildCount() > 300)
            feed.removeViews(0, 40);
        update();
        bottom();
    }
    void loadHistory(JSONObject o) {
        boolean older = o.optBoolean("older");
        int y = scroll.getScrollY(), h = feed.getHeight(), before = o.optInt("before");
        if (!older) {
            feed.removeAllViews();
            stream = null;
        } else if (feed.getChildCount() > 0)
            feed.removeViewAt(0);
        JSONArray items = o.optJSONArray("items");
        int index = 0;
        if (before > 0) {
            TextView more = label("↑   Messages précédents", 14, accent);
            more.setGravity(Gravity.CENTER);
            more.setOnClickListener(v -> {
                if (!busy && online) {
                    busy = true;
                    update();
                    if (!send("older", "before", before, "id", selected,
                            "revision", viewState.optLong("revision")))
                        reconnect();
                }
            });
            feed.addView(more, index++, lp(MATCH, 50, 0));
        }
        for (int i = 0; i < items.length(); i++) {
            JSONArray row = items.optJSONArray(i);
            feed.addView(message("user", row.optString(0)), index++, lp(MATCH, WRAP, 0));
            feed.addView(message("answer", row.optString(1)), index++, lp(MATCH, WRAP, 0));
        }
        if (older)
            scroll.post(() -> scroll.scrollTo(0, y + feed.getHeight() - h));
        else
            bottom();
        update();
    }
    private void continuousMenu() {
        if (!online)
            return;
        if (busy && continuousTask) {
            choose("Continu · " + deadline,
                new String[][] {{"État", "Appels et échéance"}, {"Pause", "Après l’étape en cours"},
                    {"Annuler", "Arrêter cette tâche"}},
                "", i -> {
                    if (i >= 0 && busy && continuousTask)
                        send("control", "id", selected, "task", task, "action",
                            new String[] {"status", "pause", "cancel"}[i]);
                });
            return;
        }
        if (busy)
            return;
        if (nativePersistent) {
            command("/persistent");
            return;
        }
        if (!eligible) {
            Toast.makeText(this, "Choisis un modèle de conversation", Toast.LENGTH_SHORT).show();
            return;
        }
        if (!continuousTask) {
            command("/continu");
            return;
        }
        choose("Continu · " + deadline,
            new String[][] {{"État", "/continu status"}, {"Reprendre", "/continue"},
                {"Pause", "/continu pause"}, {"Renouveler pour 24 h", "/continu renew"},
                {"Annuler", "/cancel"}},
            "", i -> {
                if (i >= 0)
                    command(new String[] {
                        "/continu status", "/continue", "/continu pause", "/continu renew", "/cancel"}[i]);
            });
    }
    void settings() {
        if (busy && continuousTask) {
            continuousMenu();
            return;
        }
        String[] channels = {"Automatique", "Wi-Fi uniquement", "Relais uniquement"};
        String[][] options = {{"Fournisseur", "/provider"}, {"Clés API", "/keys"}, {"Modèle", "/models"},
            {nativePersistent    ? "Persistent · Astra"
                    : continuous ? "Continu · actif"
                                 : "Continu · 24 h",
                nativePersistent ? "/persistent" : "/continu"},
            {"Changer de dossier", "/cd"}, {"Consommation", "/usage key"}, {"Autorisations", "/permission"},
            {"État de la session", "/status"}, {"Connexion", channels[mode]}, {"Reconnexion", ""},
            {"Quitter", ""}};
        choose("ASCLII", options, "", i -> {
            if (i < 0)
                return;
            String action = options[i][1];
            if (action.equals(channels[mode])) {
                choose("Connexion",
                    new String[][] {{"Automatique", "Wi-Fi puis relais"},
                        {"Wi-Fi uniquement", "Liaison locale directe"},
                        {"Relais uniquement", "5G ou réseau extérieur"}},
                    "", j -> {
                        if (j < 0)
                            return;
                        mode = j;
                        getPreferences(0).edit().putInt("mode", mode).apply();
                        if (j == 1 && Build.VERSION.SDK_INT >= 37
                            && checkSelfPermission(Link.LAN) != PackageManager.PERMISSION_GRANTED)
                            requestPermissions(new String[] {Link.LAN}, 1);
                        else
                            reconnect();
                    });
            } else if (options[i][0].equals("Reconnexion"))
                reconnect();
            else if (options[i][0].equals("Quitter"))
                finish();
            else if (!online || busy)
                Toast.makeText(this, "Attends la connexion au PC", Toast.LENGTH_SHORT).show();
            else if (action.equals("/continu") || action.equals("/persistent"))
                continuousMenu();
            else if (action.equals("/cd"))
                changeFolder();
            else
                command(action);
        });
    }
    void commands() {
        if (!online || busy)
            return;
        String[][] rows = new String[commands.length()][2];
        for (int i = 0; i < rows.length; i++) {
            JSONArray row = commands.optJSONArray(i);
            rows[i][0] = "/" + row.optString(0);
            String aliases =
                row.optJSONArray(3).toString().replaceAll("[\\[\\]\\\"]", "").replace(",", " · ");
            rows[i][1] = row.optString(1) + (aliases.isEmpty() ? "" : "\n" + aliases);
        }
        choose("Commandes", rows, "", i -> {
            if (i < 0)
                return;
            String value = rows[i][0];
            String args = commands.optJSONArray(i).optString(2);
            if (input.getText().toString().equals("/"))
                input.setText("");
            if (args.isEmpty())
                command(value);
            else {
                input.setText(value + " " + input.getText().toString());
                input.setSelection(input.length());
                keyboard(input);
            }
        });
    }
    // Seule l'archive déjà chiffrée traverse la liaison. Android ne décompresse rien.
    private void saveArchive(String name, String payload) {
        new Thread(() -> {
            Uri uri = null;
            ContentResolver resolver = getContentResolver();
            try {
                byte[] zip = Base64.decode(payload, Base64.NO_WRAP);
                if (zip.length < 30 || zip[0] != 'P' || zip[1] != 'K' || (zip[6] & 1) == 0
                    || !name.toLowerCase(Locale.ROOT).endsWith(".zip") || name.contains("/")
                    || name.contains("\\")) {
                    throw new IOException("Format incorrect");
                }
                ContentValues meta = new ContentValues();
                meta.put(MediaStore.Downloads.DISPLAY_NAME, name);
                meta.put(MediaStore.Downloads.MIME_TYPE, "application/zip");
                meta.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/ASCLII");
                meta.put(MediaStore.Downloads.IS_PENDING, 1);
                uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, meta);
                if (uri == null)
                    throw new IOException();
                try (OutputStream output = resolver.openOutputStream(uri, "w")) {
                    if (output == null)
                        throw new IOException();
                    output.write(zip);
                }
                meta.clear();
                meta.put(MediaStore.Downloads.IS_PENDING, 0);
                if (resolver.update(uri, meta, null, null) != 1)
                    throw new IOException();
                main.post(() -> line("ok", "Archive enregistrée dans Téléchargements/ASCLII."));
            } catch (IOException | RuntimeException error) {
                if (uri != null) {
                    try {
                        resolver.delete(uri, null, null);
                    } catch (RuntimeException ignored) {
                    }
                }
                main.post(() -> line("error", "Échec de la copie Android. L’archive reste sur le PC."));
            }
        }, "ASCLII-export").start();
    }

    void reply(JSONObject o) {
        String nonce = o.optString("nonce"), kind = o.optString("mode"), title = o.optString("title");
        Link source = link;
        Consumer<String> result = value -> {
            if (source == link && online && !send("reply", "nonce", nonce, "value", value))
                reconnect();
        };
        if ("pick".equals(kind)) {
            JSONArray data = o.optJSONArray("items");
            String[][] rows = new String[data.length()][2];
            for (int i = 0; i < data.length(); i++) {
                JSONArray row = data.optJSONArray(i);
                rows[i][0] = row.optString(0);
                rows[i][1] = row.optString(1);
            }
            choose(title, rows, o.optString("selected"), i -> result.accept(i < 0 ? "" : String.valueOf(i)));
        } else if ("confirm".equals(kind)) {
            AlertDialog dlg = new AlertDialog.Builder(this)
                                  .setTitle("Autoriser cette action sur le PC ?")
                                  .setMessage(title)
                                  .setPositiveButton("Autoriser", (d, i) -> result.accept("yes"))
                                  .setNegativeButton("Refuser", (d, i) -> result.accept(""))
                                  .setOnCancelListener(d -> result.accept(""))
                                  .create();
            sheet = dlg;
            dlg.setOnDismissListener(d -> {
                if (sheet == dlg)
                    sheet = null;
            });
            dlg.show();
        } else
            prompt(title, o.optString("initial"), kind.equals("secret"), result);
    }

    void prompt(String title, String initial, boolean secret, Consumer<String> result) {
        boolean password = secret && title.toLowerCase(Locale.ROOT).contains("mot de passe");
        EditText edit = field(password ? "Mot de passe" : secret ? "Clé API" : "Saisir une valeur");
        edit.setSingleLine(true);
        edit.setText(initial);
        if (secret)
            edit.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        edit.setSelection(edit.length());
        pad(edit, 22, 18);
        AlertDialog dlg = new AlertDialog.Builder(this)
                              .setTitle(title)
                              .setView(edit)
                              .setPositiveButton("Valider",
                                  (d, i)
                                      -> result.accept(secret ? edit.getText().toString()
                                                              : edit.getText().toString().trim()))
                              .setNegativeButton("Annuler", (d, i) -> result.accept(""))
                              .setOnCancelListener(d -> result.accept(""))
                              .create();
        sheet = dlg;
        if (secret)
            dlg.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        dlg.setOnDismissListener(d -> {
            edit.setText("");
            if (sheet == dlg)
                sheet = null;
        });
        dlg.show();
        keyboard(edit);
    }

    void choose(String caption, String[][] data, String selectedKey, Consumer<Integer> pick) {
        hideKeyboard();
        Dialog dlg = new Dialog(this);
        dlg.requestWindowFeature(Window.FEATURE_NO_TITLE);
        LinearLayout content = box(LinearLayout.VERTICAL);
        content.setBackground(shape(0xff171419, 22));
        pad(content, 16, 12);
        LinearLayout title = box(LinearLayout.HORIZONTAL);
        TextView header = label(caption, 18, FG);
        header.setTypeface(Typeface.DEFAULT_BOLD);
        pad(header, 6, 6);
        title.addView(header, lp(0, WRAP, 1));
        title.addView(mark("close", "Fermer", dlg::cancel), lp(42, 44, 0));
        content.addView(title, lp(MATCH, WRAP, 0));
        EditText search = field("Filtrer…");
        search.setSingleLine(true);
        search.setBackground(shape(0xff242127, 13));
        pad(search, 14, 9);
        if (data.length > 8)
            content.addView(search, lp(MATCH, 46, 0));
        ListView list = new ListView(this);
        list.setDivider(null);
        ArrayList<Integer> indices = new ArrayList<>();
        BaseAdapter adapter = new BaseAdapter() {
            public int getCount() {
                return indices.size();
            }
            public Object getItem(int i) {
                return indices.get(i);
            }
            public long getItemId(int i) {
                return indices.get(i);
            }
            public View getView(int i, View unused, ViewGroup parent) {
                String[] row = data[indices.get(i)];
                LinearLayout item = box(LinearLayout.VERTICAL);
                pad(item, 7, 12);
                boolean chosen = row[0].equals(selectedKey);
                TextView name =
                    label((chosen ? "✓  " : "") + row[0], 15, chosen || row[0].startsWith("/") ? accent : FG);
                name.setTypeface(Typeface.MONOSPACE);
                item.addView(name, lp(MATCH, WRAP, 0));
                if (!row[1].isEmpty()) {
                    TextView sub = label(row[1], 13, DIM);
                    sub.setPadding(0, dp(4), 0, 0);
                    item.addView(sub, lp(MATCH, WRAP, 0));
                }
                return item;
            }
        };
        Consumer<String> filter = q -> {
            indices.clear();
            String value = q.toLowerCase(Locale.ROOT);
            for (int i = 0; i < data.length; i++)
                if ((data[i][0] + " " + data[i][1]).toLowerCase(Locale.ROOT).contains(value))
                    indices.add(i);
            adapter.notifyDataSetChanged();
        };
        list.setAdapter(adapter);
        filter.accept("");
        watch(search, filter);
        list.setOnItemClickListener((v, row, i, id) -> {
            int choice = indices.get(i);
            dlg.dismiss();
            pick.accept(choice);
        });
        content.addView(list, lp(MATCH, 0, 1));
        dlg.setContentView(content);
        dlg.setOnCancelListener(d -> pick.accept(-1));
        dlg.setOnDismissListener(d -> {
            if (sheet == dlg)
                sheet = null;
        });
        Window w = dlg.getWindow();
        w.setBackgroundDrawableResource(android.R.color.transparent);
        w.setGravity(Gravity.BOTTOM);
        w.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        sheet = dlg;
        dlg.show();
        int screen = getResources().getDisplayMetrics().heightPixels;
        w.setLayout(MATCH, Math.min((int) (screen * .81f), dp(106 + Math.min(11, data.length) * 76)));
    }

    void demo() {
        preview = true;
        scroll.setVisibility(View.GONE);
        bloom.setAlpha(1f);
        bloom.show("veille");
        bloom.setOnClickListener(v -> {
            bloom.setOnClickListener(null);
            scroll.setVisibility(View.VISIBLE);
            preview = false;
            update();
        });
    }
}
