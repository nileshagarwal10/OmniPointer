package com.omnipointer.app

import android.content.ComponentName
import android.content.Context
import android.net.ConnectivityManager
import android.provider.Settings
import java.net.Inet4Address

/** The accessibility service's state; turning it on is [Distribution]'s (it differs per build). */
object A11y {
    fun component(ctx: Context): String =
        ComponentName(ctx, OmniAccessibilityService::class.java).flattenToString()

    fun isEnabled(ctx: Context): Boolean {
        val list = Settings.Secure.getString(ctx.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES) ?: ""
        val me = component(ctx)
        val short = me.replace("/${ctx.packageName}.", "/.")
        return list.split(':').any { it.equals(me, true) || it.equals(short, true) }
    }

    /** Returns true if the service is (now) switched on in the system settings. */
    fun ensureEnabled(ctx: Context): Boolean = isEnabled(ctx) || Distribution.selfEnable(ctx)

    /** This device's Wi-Fi/Ethernet IPv4 address, for the ADB setup instructions. */
    fun ipAddress(ctx: Context): String? {
        val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val props = cm.getLinkProperties(cm.activeNetwork) ?: return null
        return props.linkAddresses.map { it.address }.firstOrNull { it is Inet4Address && !it.isLoopbackAddress }
            ?.hostAddress
    }
}
