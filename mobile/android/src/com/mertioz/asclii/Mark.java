package com.mertioz.asclii;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;

final class Mark extends View {
    final String shape;
    final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    Mark(Context c, String shape, String label, int color) {
        super(c);
        this.shape = shape;
        setContentDescription(label);
        setFocusable(true);
        p.setColor(color);
        p.setStrokeCap(Paint.Cap.ROUND);
        p.setStrokeJoin(Paint.Join.ROUND);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(1.7f);
    }
    void tint(int color) {
        p.setColor(color);
        invalidate();
    }
    @Override
    public void onDraw(Canvas c) {
        float s = getResources().getDisplayMetrics().density;
        c.translate(getWidth() / 2f, getHeight() / 2f);
        c.scale(s, s);
        if (isPressed())
            c.scale(.88f, .88f);
        switch (shape) {
            case "history":
                c.drawLine(-9, -5, 9, -5, p);
                c.drawLine(-9, 1, 5, 1, p);
                c.drawLine(-9, 7, 9, 7, p);
                break;
            case "plus":
                c.drawLine(-8, 0, 8, 0, p);
                c.drawLine(0, -8, 0, 8, p);
                break;
            case "send":
                c.drawLine(0, 8, 0, -8, p);
                c.drawLine(0, -8, 7, -1, p);
                c.drawLine(0, -8, -7, -1, p);
                break;
            case "slash":
                c.drawLine(-4, 8, 4, -8, p);
                break;
            case "controls":
                c.drawLine(-9, -5, -6, -5, p);
                c.drawLine(-1, -5, 9, -5, p);
                c.drawCircle(-3.5f, -5, 2.5f, p);
                c.drawLine(-9, 5, 1, 5, p);
                c.drawLine(6, 5, 9, 5, p);
                c.drawCircle(3.5f, 5, 2.5f, p);
                break;
            case "close":
                c.drawLine(-6, -6, 6, 6, p);
                c.drawLine(6, -6, -6, 6, p);
                break;
            case "folder":
                Path path = new Path();
                path.moveTo(-8, -6);
                path.lineTo(-2, -6);
                path.lineTo(0, -4);
                path.lineTo(8, -4);
                path.lineTo(8, 6);
                path.lineTo(-8, 6);
                path.close();
                c.drawPath(path, p);
                break;
        }
    }
}
