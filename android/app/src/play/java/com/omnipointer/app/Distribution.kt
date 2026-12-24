package com.omnipointer.app

import android.content.Context

/**
 * The Google Play build, for phones and tablets: the user turns the accessibility service on in Settings, after
 * the in-app disclosure ([AccessibilityConsent]). It never changes system settings itself.
 */
object Distribution {
    const val PLAY = true

    @Suppress("UNUSED_PARAMETER")
    fun selfEnable(ctx: Context) = false
}
