package com.geospace.android;

import java.io.IOException;
import java.io.InputStream;
import java.io.InterruptedIOException;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.util.concurrent.atomic.AtomicBoolean;

/** GET one managed TIFF. Neither a URL nor credentials are accepted from JavaScript. */
final class RasterTransfer {
    // Matches the server's managed-upload ceiling; this is not the conversion/Base64 budget.
    private static final long MAX_BYTES = 1L << 30;
    private final URL url;

    RasterTransfer(String pairedOrigin, String project, String layer, String variant) {
        URI origin = URI.create(pairedOrigin);
        if (!("http".equals(origin.getScheme()) || "https".equals(origin.getScheme())) ||
                origin.getHost() == null || origin.getUserInfo() != null ||
                !origin.getRawPath().isEmpty() || origin.getRawQuery() != null || origin.getRawFragment() != null ||
                !project.matches("[A-Za-z0-9-]{1,128}") || !layer.matches("[A-Za-z0-9-]{1,128}") ||
                !("original".equals(variant) || "layer".equals(variant))) {
            throw new IllegalArgumentException("无效的工程栅格下载请求");
        }
        try {
            url = origin.resolve("/api/geospace/download?project_id=" + project + "&layer_id=" + layer +
                    ("original".equals(variant) ? "&variant=original" : "")).toURL();
        } catch (Exception e) {
            throw new IllegalArgumentException("无效的配对地址", e);
        }
    }

    String cookieUrl() { return url.toString(); }

    long writeTo(OutputStream output, String webViewCookies, AtomicBoolean cancelled) throws IOException {
        checkCancelled(cancelled);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        try {
            conn.setInstanceFollowRedirects(false);
            conn.setUseCaches(false);
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(15000);
            conn.setRequestProperty("Accept", "image/tiff");
            conn.setRequestProperty("Accept-Encoding", "identity");
            if (webViewCookies != null) {
                for (String entry : webViewCookies.split(";")) {
                    String cookie = entry.trim();
                    if (cookie.startsWith("geospace_session=") && !cookie.contains("\r") && !cookie.contains("\n")) {
                        conn.setRequestProperty("Cookie", cookie);
                        break;
                    }
                }
            }
            if (conn.getResponseCode() != HttpURLConnection.HTTP_OK)
                throw new IOException("下载失败 (HTTP " + conn.getResponseCode() + ")，请检查配对和图层");
            String mime = conn.getContentType();
            if (mime == null || !"image/tiff".equalsIgnoreCase(mime.split(";", 2)[0].trim()))
                throw new IOException("服务端未返回 GeoTIFF 文件");
            long expected = conn.getContentLengthLong();
            if (expected > MAX_BYTES) throw new IOException("原件下载超过 1 GiB 限制");
            long total = 0;
            byte[] buf = new byte[64 * 1024];
            try (InputStream input = conn.getInputStream()) {
                while (true) {
                    checkCancelled(cancelled);
                    int n = input.read(buf);
                    if (n == -1) break;
                    checkCancelled(cancelled);
                    total += n;
                    if (total > MAX_BYTES) throw new IOException("原件下载超过 1 GiB 限制");
                    output.write(buf, 0, n);
                }
            }
            checkCancelled(cancelled);
            if (total == 0 || (expected >= 0 && total != expected)) throw new IOException("文件传输不完整，请重新下载");
            return total;
        } finally {
            conn.disconnect();
        }
    }

    private static void checkCancelled(AtomicBoolean cancelled) throws InterruptedIOException {
        if (cancelled.get() || Thread.currentThread().isInterrupted()) throw new InterruptedIOException("下载已取消");
    }
}
