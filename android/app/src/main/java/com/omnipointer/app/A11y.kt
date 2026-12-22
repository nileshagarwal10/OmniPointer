package com.omnipointer.app

import android.Manifest
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.provider.Settings
import android.util.Log
import java.net.Inet4Address

/**
 * Turning on the accessibility service without the Settings UI. Fire OS lists only Amazon's own
 * accessibility features, so third-party services can't be enabled there. Once WRITE_SECURE_SETTINGS is
 * granted over ADB (setup-android.ps1 does it), the app enables its own service, and enables it again
 * after a reboot or an update.
 */
object A11y {
    fun component(ctx: Context): String =
        ComponentName(ctx, OmniAccessibilityService::class.java).flattenToString()

    fun canSelfEnable(ctx: Context): Boolean =
        ctx.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) == PackageManager.PERMISSION_GRANTED

    fun isEnabled(ctx: Context): Boolean {
        val list = Settings.Secure.getString(ctx.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES) ?: ""
        val me = component(ctx)
        val short = me.replace("/${ctx.packageName}.", "/.")
        return list.split(':').any { it.equals(me, true) || it.equals(short, true) }
    }

    /** Returns true if the service is (now) switched on in the system settings. */
    fun ensureEnabled(ctx: Context): Boolean {
        if (isEnabled(ctx)) return true
        if (!canSelfEnable(ctx)) return false
        return try {
            val cr = ctx.contentResolver
            val list = Settings.Secure.getString(cr, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
            val me = component(ctx)
            val next = if (list.isNullOrBlank() || list == "null") me else "$list:$me"
            Settings.Secure.putString(cr, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, next)
            Settings.Secure.putString(cr, Settings.Secure.ACCESSIBILITY_ENABLED, "1")
            true
        } catch (e: SecurityException) {
            Log.w("OmniPointer", "cannot enable accessibility service", e)
            false
        }
    }

    /** This device's Wi-Fi/Ethernet IPv4 address, for the ADB setup instructions. */
    fun ipAddress(ctx: Context): String? {
        val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val props = cm.getLinkProperties(cm.activeNetwork) ?: return null
        return props.linkAddresses.map { it.address }.firstOrNull { it is Inet4Address && !it.isLoopbackAddress }
            ?.hostAddress
    }
}

/** Re-enables the service after a reboot or an app update (only if ADB granted the permission). */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        A11y.ensureEnabled(context)
    }
}
