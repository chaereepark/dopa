package io.github.chaereepark.dopa

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ClipboardManager
import android.content.Context
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.WindowInsets
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.window.OnBackInvokedDispatcher
import android.widget.FrameLayout
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File

/** The desktop app's page in a WebView; the Python server (dopa.mobile) runs inside this process. */
class MainActivity : Activity() {
    private lateinit var web: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // a crash writes its stack here; the next start shows it instead of closing silently
        val crash = File(filesDir, "crash.txt")
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching { crash.writeText(android.util.Log.getStackTraceString(e)) }
            prev?.uncaughtException(t, e)
        }
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
                if (req.url.host == "127.0.0.1") return false
                openOutside(req.url)
                return true
            }

            // without this a WebView renderer crash takes the whole app down
            @android.annotation.TargetApi(26)
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                runCatching { crash.writeText("WebView renderer gone (crashed=${detail.didCrash()})") }
                recreate()
                return true
            }
        }
        // Android 15+ draws edge to edge, and a WebView ignores its own padding: a frame around it keeps the page
        // clear of the status bar, the camera cutout, the navigation bar and the keyboard.
        val root = FrameLayout(this)
        root.setBackgroundColor(resources.getColor(R.color.bg, theme))
        root.addView(web, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        if (Build.VERSION.SDK_INT >= 30) {
            root.setOnApplyWindowInsetsListener { v, insets ->
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
                v.setPadding(b.left, b.top, b.right, b.bottom)
                WindowInsets.CONSUMED
            }
        }
        setContentView(root)
        // Android 13+: the back gesture (predictive back; onBackPressed is no longer called with targetSdk 36)
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }
        }
        if (crash.exists()) {
            val text = crash.readText().take(3000)
            crash.delete()
            AlertDialog.Builder(this).setTitle("Dopa crashed last time").setMessage(text)
                .setPositiveButton("OK", null).show()
        }
        Thread {  // the server may be gone (process restarted): start() is idempotent and hands out a fresh nonce
            try {
                if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
                val url = Python.getInstance().getModule("dopa.mobile")
                    .callAttr("start", filesDir.absolutePath).toString()
                runOnUiThread { web.loadUrl(url) }
            } catch (e: Throwable) {
                val msg = android.util.Log.getStackTraceString(e)
                runOnUiThread {
                    web.loadDataWithBaseURL(null, "<pre style='white-space:pre-wrap;font-size:12px;padding:12px'>" +
                        android.text.Html.escapeHtml("Dopa could not start\n\n$msg") + "</pre>", "text/html", "utf-8", null)
                }
            }
        }.start()
    }

    /** Back from Google's key page: hand a copied Gemini key to the page (only text shaped like a key; Android 10+
     *  lets an app read the clipboard only while it has focus). The page takes it only right after "Get a key". */
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus || !::web.isInitialized) return
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = runCatching { cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()?.trim() }.getOrNull() ?: return
        if (!Regex("AIza[0-9A-Za-z_-]{35}").matches(text)) return
        web.evaluateJavascript("typeof dopaClip == 'function' && dopaClip('$text')") { took ->
            if (took == "true" && Build.VERSION.SDK_INT >= 28) runCatching { cm.clearPrimaryClip() }
        }
    }

    /** Slack, GitHub, Jira, Gmail...: their app when one handles the link, else the browser. */
    private fun openOutside(url: Uri) {
        val view = Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE)
        val tries = mutableListOf<Intent>()
        if (Build.VERSION.SDK_INT >= 30) tries += Intent(view).addFlags(Intent.FLAG_ACTIVITY_REQUIRE_NON_BROWSER)
        if (url.host == "mail.google.com") tries += Intent(view).setPackage("com.google.android.gm")
        tries += view
        for (i in tries) {
            try {
                startActivity(i)
                return
            } catch (_: ActivityNotFoundException) {
            }
        }
    }

    /** The page closes its open sheet or goes to the previous page; when it has nothing left, leave (server stays warm). */
    private fun back() {
        web.evaluateJavascript("typeof dopaBack == 'function' && dopaBack()") { handled ->
            if (handled != "true") moveTaskToBack(true)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {  // Android 12 and older
        back()
    }
}
