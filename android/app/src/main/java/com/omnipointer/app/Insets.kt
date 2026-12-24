package com.omnipointer.app

import android.os.Build
import android.view.View
import android.view.WindowInsets

/**
 * Android 15+ draws apps edge to edge (target API 35 and up): keeps this view's content clear of the status and
 * navigation bars, the display cutout and the on-screen keyboard by adding them to its padding.
 */
fun View.padForSystemBars() {
    if (Build.VERSION.SDK_INT < 35) return
    val left = paddingLeft
    val top = paddingTop
    val right = paddingRight
    val bottom = paddingBottom
    setOnApplyWindowInsetsListener { v, insets ->
        val i = insets.getInsets(
            WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
        v.setPadding(left + i.left, top + i.top, right + i.right, bottom + i.bottom)
        insets
    }
    requestApplyInsets()
}
