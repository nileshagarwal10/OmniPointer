package com.omnipointer.app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.res.Configuration
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import android.view.Display
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.FrameLayout
import android.widget.Toast
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import kotlin.concurrent.thread
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Target side on Android / Fire TV: draws a cursor overlay and turns the shared mouse & keyboard
 * into gestures, global actions and text edits (Android has no public API for raw mouse injection).
 */
class OmniAccessibilityService : AccessibilityService() {
    private lateinit var wm: WindowManager
    private val ui = Handler(Looper.getMainLooper())
    private var overlay: FrameLayout? = null
    private var cursor: CursorView? = null
    private val origin = IntArray(2)
    private var x = 0f
    private var y = 0f
    private var visible = false

    private var downAt = 0L
    private var downX = 0f
    private var downY = 0f
    private val dragPath = ArrayList<Pair<Float, Float>>()
    private var leftDown = false

    private val held = HashSet<String>()
    private var caps = false
    private var wheelAcc = 0f
    private var hWheelAcc = 0f
    private var wheelPending = false

    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (i.action == Intent.ACTION_SCREEN_OFF) { showCursor(false); releaseAll() }
            OmniHub.reportStatus(this@OmniAccessibilityService)
        }
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        // Google Play build: the service only works after the in-app disclosure (AccessibilityConsent). Turned on
        // straight from Settings, it switches itself off again and opens the app, which shows the disclosure.
        if (Distribution.PLAY && !Prefs.a11yConsent(this)) {
            startActivity(Intent(this, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                .putExtra(MainActivity.EXTRA_ASK_CONSENT, true))
            disableSelf()
            return
        }
        wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        OmniHub.service = this
        val filter = IntentFilter().apply { addAction(Intent.ACTION_SCREEN_ON); addAction(Intent.ACTION_SCREEN_OFF) }
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(screenReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        else registerReceiver(screenReceiver, filter)
        OmniHub.connectIfConfigured(this)
        OmniHub.reportStatus(this)
        OmniHub.serviceChanged()
        ClipSync.watch(this)
        if (packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK)) KeyInjector.start(this, asked = false)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (OmniHub.service !== this) return
        OmniHub.reportScreen(this)   // rotation changes the screen size the hub maps onto
    }

    override fun onUnbind(intent: Intent?): Boolean {
        shutdown()
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        shutdown()
        super.onDestroy()
    }

    private fun shutdown() {
        if (OmniHub.service !== this) return
        OmniHub.service = null
        try { unregisterReceiver(screenReceiver) } catch (_: Exception) {}
        showCursor(false)
        OmniHub.reportStatus(this)   // "accessibility off": the hub stops sending the pointer here
        OmniHub.serviceChanged()
    }

    fun handle(msg: JSONObject) {
        when (msg.optString("t")) {
            "enter" -> showCursor(true)
            "leave" -> { showCursor(false); releaseAll() }
            "pos" -> moveTo(msg.optDouble("x").toFloat(), msg.optDouble("y").toFloat())
            "btn" -> onButton(msg.optString("b"), msg.optBoolean("down"))
            "wheel" -> onWheel(msg.optDouble("dx", 0.0).toFloat(), msg.optDouble("dy", 0.0).toFloat())
            "key" -> onKey(msg.optString("k"), msg.optBoolean("down"))
            "identify" -> Toast.makeText(this, msg.optString("label", "OmniPointer"), Toast.LENGTH_LONG).show()
            "snap" -> snapshot(msg.optInt("w", 320).coerceIn(16, 640))
        }
    }

    // ---------------------------------------------------------------- preview
    private var lastShot = 0L

    /** A small picture of this screen for the hub's layout page. */
    private fun snapshot(maxW: Int) {
        if (Build.VERSION.SDK_INT < 30) {
            KeyInjector.screenshot(maxW)   // older Fire OS: the TV input helper can take one
            return
        }
        val now = SystemClock.uptimeMillis()
        if (now - lastShot < 2000) return
        lastShot = now
        try {
            takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, shotCallback(maxW))
        } catch (e: Exception) {
            Log.w("OmniPointer", "screen preview unavailable", e)
        }
    }

    @android.annotation.TargetApi(30)
    private fun shotCallback(maxW: Int) = object : TakeScreenshotCallback {
        override fun onSuccess(shot: ScreenshotResult) {
            thread(name = "omp-shot") {
                try {
                    val hw = Bitmap.wrapHardwareBuffer(shot.hardwareBuffer, shot.colorSpace)
                    shot.hardwareBuffer.close()
                    val bmp = hw?.copy(Bitmap.Config.ARGB_8888, false) ?: return@thread
                    hw.recycle()
                    val w = min(maxW, bmp.width)
                    val small = Bitmap.createScaledBitmap(bmp, w, max(1, bmp.height * w / bmp.width), true)
                    val jpg = ByteArrayOutputStream()
                    small.compress(Bitmap.CompressFormat.JPEG, 70, jpg)
                    OmniHub.sendSnapshot(Base64.encodeToString(jpg.toByteArray(), Base64.NO_WRAP), "image/jpeg")
                } catch (e: Exception) {
                    Log.w("OmniPointer", "screen preview failed", e)
                }
            }
        }

        override fun onFailure(errorCode: Int) {}
    }

    // ------------------------------------------------------------------ cursor
    private class CursorView(ctx: Context) : View(ctx) {
        private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; style = Paint.Style.FILL }
        private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.BLACK; style = Paint.Style.STROKE; strokeWidth = 3f
        }
        val tipX get() = 2 * width / 24f
        val tipY get() = 1 * height / 24f
        override fun onDraw(canvas: Canvas) {
            val s = width / 24f
            val p = Path().apply {
                moveTo(2 * s, 1 * s); lineTo(2 * s, 19 * s); lineTo(7 * s, 14.5f * s); lineTo(10.5f * s, 22 * s)
                lineTo(13.5f * s, 20.5f * s); lineTo(10 * s, 13.5f * s); lineTo(16 * s, 13.5f * s); close()
            }
            canvas.drawPath(p, fill)
            canvas.drawPath(p, stroke)
        }
    }

    /**
     * The cursor lives in a full-screen, click-through overlay that exists only while the pointer is
     * on this device. Moving it is a cheap translation (no window relayout per mouse event), and the
     * overlay keeps the screen awake so the display can't time out under the pointer.
     */
    private fun showCursor(show: Boolean) {
        if (show == visible) return
        visible = show
        if (show) attachOverlay() else detachOverlay()
    }

    private fun attachOverlay() {
        if (overlay != null || !::wm.isInitialized) return
        val size = (26 * resources.displayMetrics.density).toInt()
        val root = FrameLayout(this)
        val cv = CursorView(this)
        root.addView(cv, FrameLayout.LayoutParams(size, size))
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
                WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON,
            PixelFormat.TRANSLUCENT,
        ).apply { gravity = Gravity.TOP or Gravity.START }
        if (Build.VERSION.SDK_INT >= 30) {
            lp.fitInsetsTypes = 0
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
        } else if (Build.VERSION.SDK_INT >= 28) {
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        root.addOnLayoutChangeListener { v, _, _, _, _, _, _, _, _ ->
            v.getLocationOnScreen(origin)   // compensate if the system offsets the overlay
            placeCursor()
        }
        try {
            wm.addView(root, lp)
        } catch (e: Exception) {
            Log.w("OmniPointer", "cannot show cursor", e)
            return
        }
        overlay = root
        cursor = cv
        placeCursor()
    }

    private fun detachOverlay() {
        overlay?.let { try { wm.removeView(it) } catch (_: Exception) {} }
        overlay = null
        cursor = null
    }

    private fun placeCursor() {
        val cv = cursor ?: return
        val root = overlay ?: return
        // Near the right or bottom edge the arrow is mirrored around its tip so it stays on screen.
        cv.pivotX = cv.tipX
        cv.pivotY = cv.tipY
        cv.scaleX = if (root.width > 0 && x - origin[0] + cv.width - cv.tipX > root.width) -1f else 1f
        cv.scaleY = if (root.height > 0 && y - origin[1] + cv.height - cv.tipY > root.height) -1f else 1f
        cv.translationX = x - origin[0] - cv.tipX
        cv.translationY = y - origin[1] - cv.tipY
    }

    private fun moveTo(nx: Float, ny: Float) {
        x = nx; y = ny
        if (!visible) showCursor(true)
        if (leftDown) dragPath.add(x to y)
        placeCursor()
    }

    // ----------------------------------------------------------------- pointer
    private fun stroke(points: List<Pair<Float, Float>>, duration: Long) {
        val path = Path()
        path.moveTo(max(0f, points[0].first), max(0f, points[0].second))
        for (i in 1 until points.size) path.lineTo(max(0f, points[i].first), max(0f, points[i].second))
        val d = duration.coerceIn(1L, GestureDescription.getMaxGestureDuration())
        val g = GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, d)).build()
        dispatchGesture(g, null, null)
    }

    private fun onButton(b: String, down: Boolean) {
        when (b) {
            "left" -> if (down) {
                leftDown = true
                downAt = SystemClock.uptimeMillis(); downX = x; downY = y
                dragPath.clear(); dragPath.add(x to y)
            } else if (leftDown) {
                leftDown = false
                val held = SystemClock.uptimeMillis() - downAt
                if (hypot(x - downX, y - downY) < 15f) {
                    stroke(listOf(downX to downY), if (held >= 500) 650 else 40)
                } else {
                    stroke(dragPath.toList(), held.coerceIn(80L, 3000L))
                }
            }
            "right", "x1" -> if (down) performGlobalAction(GLOBAL_ACTION_BACK)
            "middle" -> if (down) performGlobalAction(GLOBAL_ACTION_HOME)
            "x2" -> if (down) performGlobalAction(GLOBAL_ACTION_RECENTS)
        }
    }

    private fun onWheel(dx: Float, dy: Float) {
        if (KeyInjector.wheel(x, y, dy, dx)) return   // a real mouse wheel (TV input helper)
        wheelAcc += dy; hWheelAcc += dx
        if (wheelPending) return
        wheelPending = true
        ui.postDelayed({
            wheelPending = false
            val (w, h) = screenSize(this)
            val vy = (wheelAcc * h * 0.12f).coerceIn(-h * 0.6f, h * 0.6f)
            val vx = (hWheelAcc * w * 0.12f).coerceIn(-w * 0.6f, w * 0.6f)
            wheelAcc = 0f; hWheelAcc = 0f
            if (vx == 0f && vy == 0f) return@postDelayed
            val sx = x.coerceIn(1f, w - 2f); val sy = y.coerceIn(1f, h - 2f)
            val ex = (sx + vx).coerceIn(1f, w - 2f); val ey = (sy + vy).coerceIn(1f, h - 2f)
            stroke(listOf(sx to sy, ex to ey), 120)
        }, 60)
    }

    // ---------------------------------------------------------------- keyboard
    private fun shift() = "shift_l" in held || "shift_r" in held
    private fun ctrl() = "ctrl_l" in held || "ctrl_r" in held || "cmd_l" in held || "cmd_r" in held

    private fun onKey(k: String, down: Boolean) {
        if (down) held.add(k) else held.remove(k)
        if (down && k == "caps_lock") caps = !caps
        // TV input helper: real key events, so arrows, OK, Back and typing work in every app.
        val code = Keys.KEYCODES[k]
        if (code != null && KeyInjector.key(down, code, Keys.metaState(held, caps))) return
        if (!down || k == "caps_lock") return
        Keys.MEDIA_CODES[k]?.let { media(it); return }
        when (k) {
            "vol_up" -> return volume(AudioManager.ADJUST_RAISE)
            "vol_down" -> return volume(AudioManager.ADJUST_LOWER)
            "mute" -> return volume(AudioManager.ADJUST_TOGGLE_MUTE)
            "escape" -> { performGlobalAction(GLOBAL_ACTION_BACK); return }
        }
        val focus = rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        if (ctrl()) { shortcut(k, focus); return }
        val ch = Keys.charFor(k, shift(), caps)
        if (ch != null) { typeText(ch.toString(), focus); return }
        if (imeKey(k)) return
        when (k) {
            "backspace" -> if (focus?.isEditable == true) editText(focus) { t, s, e ->
                if (s != e) Triple(t.removeRange(s, e), s, s)
                else if (s > 0) Triple(t.removeRange(s - 1, s), s - 1, s - 1) else null
            }
            "delete" -> if (focus?.isEditable == true) editText(focus) { t, s, e ->
                if (s != e) Triple(t.removeRange(s, e), s, s)
                else if (s < t.length) Triple(t.removeRange(s, s + 1), s, s) else null
            }
            "enter", "kp_enter" -> {
                if (focus?.isEditable == true && Build.VERSION.SDK_INT >= 30) {
                    focus.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
                } else if (focus != null) {
                    focus.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                }
            }
            "left", "right", "up", "down", "tab" -> navigate(k, focus)
            "home" -> if (focus?.isEditable != true) performGlobalAction(GLOBAL_ACTION_HOME)
        }
    }

    /** Android 13+: a real input connection into the focused text field. */
    private fun imeKey(k: String): Boolean {
        if (Build.VERSION.SDK_INT < 33) return false
        val code = Keys.ANDROID_CODES[k] ?: return false
        val ic = inputMethod?.currentInputConnection ?: return false
        val t = SystemClock.uptimeMillis()
        ic.sendKeyEvent(KeyEvent(t, t, KeyEvent.ACTION_DOWN, code, 0))
        ic.sendKeyEvent(KeyEvent(t, t, KeyEvent.ACTION_UP, code, 0))
        return true
    }

    private fun typeText(text: String, focus: AccessibilityNodeInfo?) {
        if (Build.VERSION.SDK_INT >= 33) {
            val ic = inputMethod?.currentInputConnection
            if (ic != null) { ic.commitText(text, 1, null); return }
        }
        if (focus?.isEditable == true) {
            editText(focus) { t, s, e -> Triple(t.replaceRange(s, e, text), s + text.length, s + text.length) }
        }
    }

    private fun editText(node: AccessibilityNodeInfo, edit: (String, Int, Int) -> Triple<String, Int, Int>?) {
        val current = if (node.isShowingHintText) "" else node.text?.toString() ?: ""
        var s = node.textSelectionStart
        var e = node.textSelectionEnd
        if (s < 0 || s > current.length) s = current.length
        if (e < 0 || e > current.length) e = s
        val (text, ns, ne) = edit(current, min(s, e), max(s, e)) ?: return
        node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        })
        node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, ns)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, ne)
        })
    }

    private fun shortcut(k: String, focus: AccessibilityNodeInfo?) {
        val node = focus ?: return
        when (k) {
            "c", "x" -> {
                // Android 10+ doesn't tell background apps about copies, so send the selection to the hub now.
                selection(node)?.let { ClipSync.copied(it) }
                node.performAction(if (k == "c") AccessibilityNodeInfo.ACTION_COPY else AccessibilityNodeInfo.ACTION_CUT)
            }
            "v" -> node.performAction(AccessibilityNodeInfo.ACTION_PASTE)
            "a" -> {
                val len = node.text?.length ?: 0
                node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, Bundle().apply {
                    putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, 0)
                    putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, len)
                })
            }
        }
    }

    /** The selected text of a text field, unless it's a password. */
    private fun selection(node: AccessibilityNodeInfo): String? {
        if (node.isPassword) return null
        val text = node.text?.toString() ?: return null
        val s = node.textSelectionStart.coerceIn(0, text.length)
        val e = node.textSelectionEnd.coerceIn(0, text.length)
        return if (node.textSelectionStart < 0 || s == e) null else text.substring(min(s, e), max(s, e))
    }

    /** D-pad style focus movement (Fire TV / Android TV). */
    private fun navigate(k: String, focus: AccessibilityNodeInfo?) {
        val dir = when (k) {
            "left" -> View.FOCUS_LEFT; "right" -> View.FOCUS_RIGHT
            "up" -> View.FOCUS_UP; "down" -> View.FOCUS_DOWN
            else -> if (shift()) View.FOCUS_BACKWARD else View.FOCUS_FORWARD
        }
        val next = focus?.focusSearch(dir) ?: firstFocusable(rootInActiveWindow)
        next?.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
    }

    private fun firstFocusable(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
        node ?: return null
        if (node.isFocusable && node.isVisibleToUser) return node
        for (i in 0 until node.childCount) firstFocusable(node.getChild(i))?.let { return it }
        return null
    }

    private fun media(code: Int) {
        val am = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
    }

    private fun volume(direction: Int) {
        val am = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.adjustStreamVolume(AudioManager.STREAM_MUSIC, direction, AudioManager.FLAG_SHOW_UI)
    }

    private fun releaseAll() {
        held.clear()
        leftDown = false
        dragPath.clear()
    }
}
