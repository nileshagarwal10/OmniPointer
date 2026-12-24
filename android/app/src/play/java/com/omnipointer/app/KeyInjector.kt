package com.omnipointer.app

import android.content.Context
import java.util.concurrent.CopyOnWriteArrayList

/**
 * Google Play build: no TV key helper. The full build starts one through the device's own ADB, which only TVs
 * need (Fire TV and Android TV get the full build). On phones and tablets the accessibility service handles
 * every key itself, so this stays OFF and the callers fall back to it.
 */
object KeyInjector {
    enum class State { OFF, STARTING, ASKING, READY, FAILED }

    val state = State.OFF
    val detail = ""
    val viaHub = false
    val listeners = CopyOnWriteArrayList<() -> Unit>()

    @Suppress("UNUSED_PARAMETER")
    fun start(ctx: Context, asked: Boolean) {}

    @Suppress("UNUSED_PARAMETER")
    fun fromHub(hubState: String, text: String) {}

    fun hubLost() {}

    @Suppress("UNUSED_PARAMETER")
    fun key(down: Boolean, code: Int, meta: Int) = false

    @Suppress("UNUSED_PARAMETER")
    fun wheel(x: Float, y: Float, v: Float, h: Float) = false

    @Suppress("UNUSED_PARAMETER")
    fun screenshot(width: Int) = false
}
