package com.mertioz.asclii;

import android.content.Context;
import android.graphics.*;
import android.os.SystemClock;
import android.view.View;
import java.io.*;
import java.util.Arrays;
import org.json.JSONArray;

final class Bloom extends View {
    private static final int COLS = 77, ROWS = 25, FRAME = COLS * ROWS * 2;
    private static final int[] DX = {0, 0, 0, 1, 1, 1, 0, 1}, DY = {0, 1, 2, 0, 1, 2, 3, 3};
    private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final int[] ramp = new int[31];
    private final float[][] dots = new float[31][];
    private final int[] count = new int[31];
    private byte[] cells;
    private String scene = "";
    private float rate = 1f;
    private long epoch;
    private boolean visible;

    Bloom(Context c) {
        super(c);
        ink.setStrokeCap(Paint.Cap.ROUND);
        for (int i = 0; i < 31; i++) dots[i] = new float[256];
        try {
            String[] colors = new String(asset("ramp"), java.nio.charset.StandardCharsets.UTF_8).split(" ");
            for (int i = 0; i < 31; i++) ramp[i] = Color.parseColor(colors[i]);
        } catch (IOException e) {
            Arrays.fill(ramp, 0xffe34354);
        }
        show("fleur");
    }

    // InputStream.readAllBytes n’existe qu’à partir d’Android 13.
    private byte[] asset(String name) throws IOException {
        try (InputStream input = getContext().getAssets().open(name)) {
            if (android.os.Build.VERSION.SDK_INT >= 33)
                return input.readAllBytes();
            ByteArrayOutputStream data = new ByteArrayOutputStream(input.available());
            byte[] chunk = new byte[16384];
            int n;
            while ((n = input.read(chunk)) != -1) data.write(chunk, 0, n);
            return data.toByteArray();
        }
    }

    void colors(JSONArray colors, String speed) {
        if (colors != null && colors.length() == 31)
            for (int i = 0; i < 31; i++) ramp[i] = Color.parseColor(colors.optString(i));
        rate = speed.equals("calme") ? .55f : speed.equals("rapide") ? 1.55f : 1f;
    }

    void show(String name) {
        if (name.equals("auto"))
            name = "fleur";
        if (name.equals(scene))
            return;
        if (!name.matches("fleur|papillon|atome|onde|saturne|helice|infini|cristal|noeud|veille"))
            return;
        try {
            cells = asset(name);
            epoch = SystemClock.uptimeMillis();
            scene = name;
            invalidate();
        } catch (IOException ignored) {
        }
    }

    @Override
    public void onVisibilityAggregated(boolean shown) {
        super.onVisibilityAggregated(shown);
        visible = shown;
        if (shown)
            invalidate();
    }

    @Override
    protected void onDraw(Canvas c) {
        if (!visible || cells == null || cells.length < FRAME)
            return;
        long elapsed = SystemClock.uptimeMillis() - epoch;
        int offset = ((int) (elapsed * rate * .016f) % (cells.length / FRAME)) * FRAME;
        Arrays.fill(count, 0);
        float step = Math.min(getWidth() / 148f, getHeight() / 107f);
        float left = getWidth() * .5f - 76.5f * step, top = getHeight() * .5f - 49.5f * step;
        for (int i = 0; i < ROWS * COLS; i++) {
            int b = cells[offset + i * 2] & 255;
            if (b == 0)
                continue;
            int k = cells[offset + i * 2 + 1] & 255;
            int x = i % COLS * 2, y = i / COLS * 4;
            while (b != 0) {
                int bit = Integer.numberOfTrailingZeros(b);
                if (count[k] == dots[k].length)
                    dots[k] = Arrays.copyOf(dots[k], count[k] * 2);
                dots[k][count[k]++] = left + (x + DX[bit]) * step;
                dots[k][count[k]++] = top + (y + DY[bit]) * step;
                b &= b - 1;
            }
        }
        ink.setStrokeWidth(Math.max(1, step * .86f));
        for (int i = 0; i < 31; i++)
            if (count[i] > 0) {
                ink.setColor(ramp[i]);
                c.drawPoints(dots[i], 0, count[i], ink);
            }
        postInvalidateDelayed(60);
    }
}
