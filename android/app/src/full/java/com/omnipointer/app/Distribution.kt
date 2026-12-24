package com.omnipointer.app

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.provider.Settings
import android.util.Log

/** The full build: the website's APK, the one the desktop app installs, and Fire TV / Android TV. */
object Distribution {
    const val PLAY = false

    /**
     * Turns the accessibility service on without the Settings UI. Fire OS lists only Amazon's own accessibility
     * features, so third-party services can't be enabled there. Once WRITE_SECURE_SETTINGS is granted over ADB
     * (setup-android.ps1 and the desktop app's setup do it), the app enables its own service, and enables it again
     * after a reboot or an update. Returns true if it switched the service on.
     */
    fun selfEnable(ctx: Context): Boolean {
        if (ctx.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) != PackageManager.PERMISSION_GRANTED) {
            return false
        }
        return try {
            val cr = ctx.contentResolver
            val list = Settings.Secure.getString(cr, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
            val me = A11y.component(ctx)
            val next = if (list.isNullOrBlank() || list == "null") me else "$list:$me"
            Settings.Secure.putString(cr, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, next)
            Settings.Secure.putString(cr, Settings.Secure.ACCESSIBILITY_ENABLED, "1")
            true
        } catch (e: SecurityException) {
            Log.w("OmniPointer", "cannot enable accessibility service", e)
            false
        }
    }
}

/** Re-enables the service after a reboot or an app update (only if ADB granted the permission). */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        A11y.ensureEnabled(context)
    }
}
