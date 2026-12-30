package app.oldhands;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

/** Shows Oldhands, lends it the microphone, and hands the teacher's link to Android's share sheet. */
public class MainActivity extends Activity {
    private static final int MIC = 1;
    private static final int DEEP = Color.rgb(20, 52, 43);

    private WebView web;
    private PermissionRequest waiting;

    private static boolean ours(Uri u) {
        Uri home = Uri.parse(BuildConfig.HOME);
        return home.getScheme().equals(u.getScheme()) && home.getAuthority().equals(u.getAuthority());
    }

    private static String page(Intent i) { return BuildConfig.HOME + ("app.oldhands.ASK".equals(i.getAction()) ? "/ask" : "/?app"); }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(DEEP);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true); // recordings that are not sent yet are kept here
        s.setMediaPlaybackRequiresUserGesture(false); // the teacher's voice starts by itself
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        web.addJavascriptInterface(new Bridge(), "OldhandsApp");
        web.setWebViewClient(new WebViewClient() {
            // Only our own pages load here, so nothing else can reach the microphone or the share sheet.
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (ours(r.getUrl())) return false;
                if ("https".equals(r.getUrl().getScheme())) startActivity(new Intent(Intent.ACTION_VIEW, r.getUrl()));
                return true;
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) v.loadDataWithBaseURL(null, OFFLINE, "text/html", "utf-8", null);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest r) {
                boolean micOnly = r.getResources().length == 1 && PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r.getResources()[0]);
                if (!ours(r.getOrigin()) || !micOnly) { r.deny(); return; }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { r.grant(r.getResources()); return; }
                waiting = r;
                requestPermissions(new String[] { Manifest.permission.RECORD_AUDIO }, MIC);
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest r) { waiting = null; }
        });
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(DEEP);
        root.addView(web);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(), insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
        setContentView(root);
        if (Build.VERSION.SDK_INT >= 33) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::back);
        web.loadUrl(page(getIntent()));
    }

    /** "Record a sound" was chosen while the app was already open. */
    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        if ("app.oldhands.ASK".equals(i.getAction())) web.loadUrl(page(i));
    }

    private void back() { if (web.canGoBack()) web.goBack(); else finish(); }
    @Override public void onBackPressed() { back(); }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (code != MIC || waiting == null) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) waiting.grant(waiting.getResources());
        else waiting.deny();
        waiting = null;
    }

    @Override protected void onPause() { super.onPause(); web.onPause(); }
    @Override protected void onResume() { super.onResume(); web.onResume(); }
    @Override protected void onDestroy() { web.destroy(); super.onDestroy(); }

    /** What the page may ask of the phone. Called off the main thread. */
    private class Bridge {
        @JavascriptInterface public void share(String text) {
            Intent send = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text);
            runOnUiThread(() -> startActivity(Intent.createChooser(send, null)));
        }
    }

    private static final String OFFLINE = "<meta name=viewport content='width=device-width'><body style='margin:0;min-height:100vh;display:grid;place-content:center;gap:16px;padding:32px;box-sizing:border-box;background:#14342b;color:#f3f8f4;font:18px sans-serif'>"
        + "<h1 style='margin:0;font-size:32px'>Oldhands needs the internet</h1><p style='margin:0'>Recordings you have not sent yet are still on this phone. Check your connection, then try again.</p>"
        + "<a href='" + BuildConfig.HOME + "/ask' style='color:#ffc83d;padding:14px 0'>Try again</a>";
}
