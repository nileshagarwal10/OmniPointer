package com.omnipointer.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.os.Bundle
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject
import kotlin.math.abs

/** Makes the phone the controller: its touchscreen becomes a trackpad, its keyboard the shared keyboard. */
class TrackpadActivity : Activity() {
    private lateinit var input: EditText
    private var ignoreText = false
    private val sentinel = "  "

    private fun send(obj: JSONObject) = OmniHub.send(obj)
    private fun key(k: String, down: Boolean) = send(JSONObject().put("t", "key").put("k", k).put("down", down))
    private fun btn(b: String, down: Boolean) = send(JSONObject().put("t", "btn").put("b", b).put("down", down))
    private fun tapKey(k: String, shift: Boolean = false) {
        if (shift) key("shift_l", true)
        key(k, true); key(k, false)
        if (shift) key("shift_l", false)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#0D1117"))
        }
        val pad = TextView(this).apply {
            text = "Trackpad\n\n1 finger: move · tap: click\n2 fingers: scroll · 2-finger tap: right click"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#8B949E"))
            setBackgroundColor(Color.parseColor("#161B22"))
            setOnTouchListener(TouchPad())
        }
        root.addView(pad, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))

        val bar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        fun barButton(label: String, onTouch: (Boolean) -> Unit) = Button(this).apply {
            text = label
            setOnTouchListener { _, ev ->
                when (ev.actionMasked) {
                    MotionEvent.ACTION_DOWN -> onTouch(true)
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> onTouch(false)
                }
                false
            }
        }.also { bar.addView(it, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)) }
        barButton("Left") { btn("left", it) }
        barButton("Right") { btn("right", it) }
        barButton("Esc") { key("escape", it) }
        barButton("⌨") { if (!it) showKeyboard() }
        root.addView(bar)

        input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            imeOptions = EditorInfo.IME_ACTION_SEND or EditorInfo.IME_FLAG_NO_EXTRACT_UI
            setText(sentinel); setSelection(sentinel.length)
            alpha = 0.01f
            addTextChangedListener(Watcher())
            setOnEditorActionListener { _, _, _ -> tapKey("enter"); true }
            setOnKeyListener { _, code, ev ->
                if (ev.action != KeyEvent.ACTION_DOWN) return@setOnKeyListener false
                when (code) {
                    KeyEvent.KEYCODE_DEL -> if (text.isEmpty()) { tapKey("backspace"); true } else false
                    KeyEvent.KEYCODE_ENTER -> { tapKey("enter"); true }
                    else -> false
                }
            }
        }
        root.addView(input, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 2))
        root.padForSystemBars()
        setContentView(root)
        send(JSONObject().put("t", "request_controller"))
    }

    override fun onDestroy() {
        send(JSONObject().put("t", "release_controller"))
        super.onDestroy()
    }

    private fun showKeyboard() {
        input.requestFocus()
        (getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager)
            .showSoftInput(input, InputMethodManager.SHOW_IMPLICIT)
    }

    private inner class Watcher : TextWatcher {
        override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
        override fun afterTextChanged(s: Editable?) {}
        override fun onTextChanged(s: CharSequence, start: Int, before: Int, count: Int) {
            if (ignoreText) return
            repeat(before) { tapKey("backspace") }
            for (c in s.subSequence(start, start + count)) {
                val (k, shift) = Keys.keyFor(c) ?: continue
                tapKey(k, shift)
            }
            input.post {
                ignoreText = true
                input.setText(sentinel); input.setSelection(sentinel.length)
                ignoreText = false
            }
        }
    }

    private inner class TouchPad : View.OnTouchListener {
        private val sensitivity = 1.6f
        private var lastX = 0f; private var lastY = 0f
        private var accX = 0f; private var accY = 0f
        private var travel = 0f
        private var downAt = 0L
        private var maxPointers = 1

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouch(v: View, ev: MotionEvent): Boolean {
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    lastX = ev.x; lastY = ev.y; travel = 0f; downAt = ev.eventTime; maxPointers = 1
                }
                MotionEvent.ACTION_POINTER_DOWN -> {
                    maxPointers = maxOf(maxPointers, ev.pointerCount)
                    lastX = avgX(ev); lastY = avgY(ev)
                }
                MotionEvent.ACTION_POINTER_UP -> { lastX = avgX(ev); lastY = avgY(ev) }
                MotionEvent.ACTION_MOVE -> {
                    val x = avgX(ev); val y = avgY(ev)
                    val dx = x - lastX; val dy = y - lastY
                    lastX = x; lastY = y
                    travel += abs(dx) + abs(dy)
                    if (ev.pointerCount >= 2) {
                        send(JSONObject().put("t", "wheel").put("dx", -dx / 60.0).put("dy", dy / 60.0))
                    } else {
                        accX += dx * sensitivity; accY += dy * sensitivity
                        val ix = accX.toInt(); val iy = accY.toInt()
                        if (ix != 0 || iy != 0) {
                            accX -= ix; accY -= iy
                            send(JSONObject().put("t", "move").put("dx", ix).put("dy", iy))
                        }
                    }
                }
                MotionEvent.ACTION_UP -> {
                    if (travel < 20f && ev.eventTime - downAt < 300) {
                        val b = if (maxPointers >= 2) "right" else "left"
                        btn(b, true); btn(b, false)
                    }
                }
            }
            return true
        }

        private fun avgX(ev: MotionEvent) = (0 until ev.pointerCount).map { ev.getX(it) }.average().toFloat()
        private fun avgY(ev: MotionEvent) = (0 until ev.pointerCount).map { ev.getY(it) }.average().toFloat()
    }
}
