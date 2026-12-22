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

    /** Real key events (TV input helper): every key, as a USB keyboard would send it. Esc = Back. */
    val KEYCODES: Map<String, Int> = buildMap {
        for (c in 'a'..'z') put(c.toString(), KeyEvent.KEYCODE_A + (c - 'a'))
        for (i in 0..9) {
            put("$i", KeyEvent.KEYCODE_0 + i)
            put("kp_$i", KeyEvent.KEYCODE_NUMPAD_0 + i)
        }
        for (i in 1..12) put("f$i", KeyEvent.KEYCODE_F1 + i - 1)
        putAll(ANDROID_CODES)
        putAll(MEDIA_CODES)
        putAll(mapOf(
            "minus" to KeyEvent.KEYCODE_MINUS, "equal" to KeyEvent.KEYCODE_EQUALS,
            "bracket_l" to KeyEvent.KEYCODE_LEFT_BRACKET, "bracket_r" to KeyEvent.KEYCODE_RIGHT_BRACKET,
            "backslash" to KeyEvent.KEYCODE_BACKSLASH, "semicolon" to KeyEvent.KEYCODE_SEMICOLON,
            "quote" to KeyEvent.KEYCODE_APOSTROPHE, "grave" to KeyEvent.KEYCODE_GRAVE,
            "comma" to KeyEvent.KEYCODE_COMMA, "period" to KeyEvent.KEYCODE_PERIOD,
            "slash" to KeyEvent.KEYCODE_SLASH, "space" to KeyEvent.KEYCODE_SPACE,
            "escape" to KeyEvent.KEYCODE_BACK, "insert" to KeyEvent.KEYCODE_INSERT, "menu" to KeyEvent.KEYCODE_MENU,
            "shift_l" to KeyEvent.KEYCODE_SHIFT_LEFT, "shift_r" to KeyEvent.KEYCODE_SHIFT_RIGHT,
            "ctrl_l" to KeyEvent.KEYCODE_CTRL_LEFT, "ctrl_r" to KeyEvent.KEYCODE_CTRL_RIGHT,
            "alt_l" to KeyEvent.KEYCODE_ALT_LEFT, "alt_r" to KeyEvent.KEYCODE_ALT_RIGHT,
            "cmd_l" to KeyEvent.KEYCODE_META_LEFT, "cmd_r" to KeyEvent.KEYCODE_META_RIGHT,
            "caps_lock" to KeyEvent.KEYCODE_CAPS_LOCK, "num_lock" to KeyEvent.KEYCODE_NUM_LOCK,
            "scroll_lock" to KeyEvent.KEYCODE_SCROLL_LOCK, "print_screen" to KeyEvent.KEYCODE_SYSRQ,
            "pause" to KeyEvent.KEYCODE_BREAK, "kp_decimal" to KeyEvent.KEYCODE_NUMPAD_DOT,
            "kp_multiply" to KeyEvent.KEYCODE_NUMPAD_MULTIPLY, "kp_add" to KeyEvent.KEYCODE_NUMPAD_ADD,
            "kp_subtract" to KeyEvent.KEYCODE_NUMPAD_SUBTRACT, "kp_divide" to KeyEvent.KEYCODE_NUMPAD_DIVIDE,
            "kp_equal" to KeyEvent.KEYCODE_NUMPAD_EQUALS, "mute" to KeyEvent.KEYCODE_VOLUME_MUTE,
            "vol_down" to KeyEvent.KEYCODE_VOLUME_DOWN, "vol_up" to KeyEvent.KEYCODE_VOLUME_UP,
        ))
    }

    private val META: Map<String, Int> = mapOf(
        "shift_l" to (KeyEvent.META_SHIFT_ON or KeyEvent.META_SHIFT_LEFT_ON),
        "shift_r" to (KeyEvent.META_SHIFT_ON or KeyEvent.META_SHIFT_RIGHT_ON),
        "ctrl_l" to (KeyEvent.META_CTRL_ON or KeyEvent.META_CTRL_LEFT_ON),
        "ctrl_r" to (KeyEvent.META_CTRL_ON or KeyEvent.META_CTRL_RIGHT_ON),
        "alt_l" to (KeyEvent.META_ALT_ON or KeyEvent.META_ALT_LEFT_ON),
        "alt_r" to (KeyEvent.META_ALT_ON or KeyEvent.META_ALT_RIGHT_ON),
        "cmd_l" to (KeyEvent.META_META_ON or KeyEvent.META_META_LEFT_ON),
        "cmd_r" to (KeyEvent.META_META_ON or KeyEvent.META_META_RIGHT_ON),
    )

    fun metaState(held: Set<String>, caps: Boolean): Int =
        held.fold(if (caps) KeyEvent.META_CAPS_LOCK_ON else 0) { m, k -> m or (META[k] ?: 0) }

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
