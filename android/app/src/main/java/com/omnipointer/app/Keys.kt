package com.omnipointer.app

import android.view.KeyEvent

/** Neutral key names (see omnipointer/keys.py) <-> characters (US layout) and Android key codes. */
object Keys {
    private val CHARS: Map<String, Pair<Char, Char>> = buildMap {
        for (c in 'a'..'z') put(c.toString(), c to c.uppercaseChar())
        val digits = ")!@#$%^&*("
        for (i in 0..9) put(i.toString(), ('0' + i) to digits[i])
        put("minus", '-' to '_'); put("equal", '=' to '+'); put("bracket_l", '[' to '{')
        put("bracket_r", ']' to '}'); put("backslash", '\\' to '|'); put("semicolon", ';' to ':')
        put("quote", '\'' to '"'); put("grave", '`' to '~'); put("comma", ',' to '<')
        put("period", '.' to '>'); put("slash", '/' to '?'); put("space", ' ' to ' ')
        for (i in 0..9) put("kp_$i", ('0' + i) to ('0' + i))
        put("kp_decimal", '.' to '.'); put("kp_multiply", '*' to '*'); put("kp_add", '+' to '+')
        put("kp_subtract", '-' to '-'); put("kp_divide", '/' to '/'); put("kp_equal", '=' to '=')
    }

    private val REVERSE: Map<Char, Pair<String, Boolean>> = buildMap {
        for ((name, pair) in CHARS) {
            if (name.startsWith("kp_")) continue
            putIfAbsent(pair.first, name to false)
            putIfAbsent(pair.second, name to (pair.second != pair.first))
        }
    }

    val ANDROID_CODES: Map<String, Int> = mapOf(
        "enter" to KeyEvent.KEYCODE_ENTER, "kp_enter" to KeyEvent.KEYCODE_NUMPAD_ENTER,
        "backspace" to KeyEvent.KEYCODE_DEL, "delete" to KeyEvent.KEYCODE_FORWARD_DEL,
        "tab" to KeyEvent.KEYCODE_TAB, "escape" to KeyEvent.KEYCODE_ESCAPE,
        "left" to KeyEvent.KEYCODE_DPAD_LEFT, "right" to KeyEvent.KEYCODE_DPAD_RIGHT,
        "up" to KeyEvent.KEYCODE_DPAD_UP, "down" to KeyEvent.KEYCODE_DPAD_DOWN,
        "home" to KeyEvent.KEYCODE_MOVE_HOME, "end" to KeyEvent.KEYCODE_MOVE_END,
        "page_up" to KeyEvent.KEYCODE_PAGE_UP, "page_down" to KeyEvent.KEYCODE_PAGE_DOWN,
    )

    val MEDIA_CODES: Map<String, Int> = mapOf(
        "media_play" to KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, "media_next" to KeyEvent.KEYCODE_MEDIA_NEXT,
        "media_prev" to KeyEvent.KEYCODE_MEDIA_PREVIOUS, "media_stop" to KeyEvent.KEYCODE_MEDIA_STOP,
    )

    fun charFor(name: String, shift: Boolean, caps: Boolean): Char? {
        val pair = CHARS[name] ?: return null
        val letter = name.length == 1 && name[0] in 'a'..'z'
        val upper = if (letter) shift xor caps else shift
        return if (upper) pair.second else pair.first
    }

    /** For the trackpad's soft keyboard: char -> (neutral key, needs shift). */
    fun keyFor(c: Char): Pair<String, Boolean>? = when (c) {
        '\n' -> "enter" to false
        '\t' -> "tab" to false
        else -> REVERSE[c]
    }
}
