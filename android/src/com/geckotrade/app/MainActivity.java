package com.geckotrade.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.JsResult;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import java.io.IOException;
import java.io.InputStream;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/**
 * Gecko Trade v9.8.0 — Hardened WebView shell serving bundled Phase 6 PWA
 * on virtual HTTPS origin https://appassets.geckotrade.local/ so:
 *  - Root-relative /styles.css, /app.js, /nse_master.js, /bse_master.js load reliably.
 *  - All 17 localStorage keys (gt_*) persist cleanly on one stable origin.
 *  - User-configured HTTPS backends (Render, Railway, Fly, custom domain) are NOT blocked
 *    by a stale host allowlist.
 *  - JSON/CSV export uses native Android Share sheet (no storage permission needed).
 *  - JSON import (<input type="file">) opens Android's document picker.
 */
public class MainActivity extends Activity {
    private static final String VIRTUAL_HOST = "appassets.geckotrade.local";
    private static final String START_URL = "https://" + VIRTUAL_HOST + "/index.html";
    private static final int FILE_CHOOSER_REQ = 1042;
    private static final int MAX_SHARE_BYTES = 512 * 1024;

    private static final Set<String> ALLOWED_ASSETS = new HashSet<>(Arrays.asList(
            "index.html",
            "styles.css",
            "app.js",
            "manifest.json",
            "sw.js",
            "icon.svg",
            "icon-192.png",
            "icon-512.png",
            "gecko_logo.png",
            "nse_master.js",
            "bse_master.js"
    ));

    private static final Map<String, String> MIME_TYPES = new HashMap<>();
    static {
        MIME_TYPES.put("html", "text/html");
        MIME_TYPES.put("css", "text/css");
        MIME_TYPES.put("js", "application/javascript");
        MIME_TYPES.put("json", "application/manifest+json");
        MIME_TYPES.put("svg", "image/svg+xml");
        MIME_TYPES.put("png", "image/png");
    }

    private WebView webView;
    private ValueCallback<Uri[]> filePathCallback;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            getWindow().setStatusBarColor(Color.BLACK);
            getWindow().setNavigationBarColor(Color.BLACK);
        }

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        root.setFitsSystemWindows(true);

        webView = new WebView(this);
        webView.setBackgroundColor(Color.BLACK);
        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        setContentView(root);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setSupportMultipleWindows(false);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setTextZoom(100);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.KITKAT) {
            WebView.setWebContentsDebuggingEnabled(false);
        }

        webView.addJavascriptInterface(new GeckoAndroidBridge(), "GeckoAndroid");
        webView.setWebViewClient(new GeckoWebViewClient());
        webView.setWebChromeClient(new GeckoWebChromeClient());

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            webView.loadUrl(START_URL);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) {
            webView.saveState(outState);
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == FILE_CHOOSER_REQ && filePathCallback != null) {
            Uri[] results = null;
            if (resultCode == Activity.RESULT_OK && data != null) {
                Uri uri = data.getData();
                if (uri != null) {
                    results = new Uri[]{uri};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
        }
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private String mimeFor(String assetName) {
        int dot = assetName.lastIndexOf('.');
        String ext = dot >= 0 ? assetName.substring(dot + 1).toLowerCase() : "";
        String m = MIME_TYPES.get(ext);
        return m != null ? m : "application/octet-stream";
    }

    private boolean isTextMime(String mime) {
        return mime.startsWith("text/") || mime.contains("javascript") || mime.contains("json") || mime.contains("svg");
    }

    private class GeckoWebViewClient extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            Uri url = request.getUrl();
            if (url == null || !VIRTUAL_HOST.equalsIgnoreCase(url.getHost())) {
                return null;
            }
            String path = url.getPath();
            if (path == null || path.isEmpty() || "/".equals(path)) {
                path = "/index.html";
            }
            if (path.startsWith("/")) {
                path = path.substring(1);
            }
            // Reject any traversal or unlisted asset
            if (path.contains("..") || path.contains("\\") || !ALLOWED_ASSETS.contains(path)) {
                return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", null, null);
            }
            try {
                InputStream is = getAssets().open(path);
                String mime = mimeFor(path);
                String enc = isTextMime(mime) ? "UTF-8" : null;
                return new WebResourceResponse(mime, enc, is);
            } catch (IOException e) {
                return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", null, null);
            }
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri url = request.getUrl();
            if (url == null) return true;
            String scheme = url.getScheme() != null ? url.getScheme().toLowerCase() : "";
            String host = url.getHost() != null ? url.getHost().toLowerCase() : "";

            if ("https".equals(scheme) && VIRTUAL_HOST.equals(host)) {
                return false;
            }
            if ("https".equals(scheme) || "http".equals(scheme)) {
                try {
                    Intent i = new Intent(Intent.ACTION_VIEW, url);
                    startActivity(i);
                } catch (Exception ignored) {}
                return true;
            }
            // Block file://, content://, javascript:, etc.
            return true;
        }
    }

    private class GeckoWebChromeClient extends WebChromeClient {
        @Override
        public boolean onJsAlert(WebView view, String url, String message, JsResult result) {
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle("Gecko Trade")
                    .setMessage(message)
                    .setPositiveButton("OK", (d, w) -> result.confirm())
                    .setOnCancelListener(d -> result.cancel())
                    .show();
            return true;
        }

        @Override
        public boolean onJsConfirm(WebView view, String url, String message, JsResult result) {
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle("Gecko Trade")
                    .setMessage(message)
                    .setPositiveButton("Confirm", (d, w) -> result.confirm())
                    .setNegativeButton("Cancel", (d, w) -> result.cancel())
                    .setOnCancelListener(d -> result.cancel())
                    .show();
            return true;
        }

        @Override
        public boolean onShowFileChooser(WebView webView, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (filePathCallback != null) {
                filePathCallback.onReceiveValue(null);
            }
            filePathCallback = callback;
            Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            intent.setType("*/*");
            intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/json", "text/plain", "text/csv"});
            try {
                startActivityForResult(Intent.createChooser(intent, "Select Gecko Trade backup"), FILE_CHOOSER_REQ);
                return true;
            } catch (Exception e) {
                filePathCallback = null;
                return false;
            }
        }
    }

    private class GeckoAndroidBridge {
        @JavascriptInterface
        public boolean shareFile(String filename, String mime, String content) {
            if (content == null || content.length() > MAX_SHARE_BYTES) {
                return false;
            }
            String safeName = (filename == null || filename.trim().isEmpty()) ? "gecko-trade-export.txt" : filename.replaceAll("[^A-Za-z0-9._-]", "_");
            String safeMime = (mime != null && (mime.startsWith("text/") || mime.equals("application/json"))) ? mime : "text/plain";
            runOnUiThread(() -> {
                try {
                    Intent send = new Intent(Intent.ACTION_SEND);
                    send.setType(safeMime);
                    send.putExtra(Intent.EXTRA_SUBJECT, safeName);
                    send.putExtra(Intent.EXTRA_TEXT, content);
                    startActivity(Intent.createChooser(send, "Save or share " + safeName));
                } catch (Exception ignored) {}
            });
            return true;
        }
    }
}
