package com.geospace.android;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.DigestOutputStream;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

/** JDK 17+ desktop smoke test of the exact network/copy code used by the Android UI (not an APK test). */
public final class RasterTransferSmoke {
    private static void require(boolean ok) {
        if (!ok) throw new AssertionError();
    }
    public static void main(String[] args) throws Exception {
        // Optional real-gateway mode: paired origin, project id, layer id, output TIFF.
        if (args.length == 4) {
            try (OutputStream out = Files.newOutputStream(Path.of(args[3]))) {
                System.out.println(new RasterTransfer(args[0], args[1], args[2], "original")
                        .writeTo(out, null, new AtomicBoolean(false)));
            }
            return;
        }
        byte[] chunk = new byte[65536];
        for (int i = 0; i < chunk.length; i++) chunk[i] = (byte)(i * 17);
        var cookie = new AtomicReference<String>();
        var query = new AtomicReference<String>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/geospace/download", exchange -> {
            try {
                query.set(exchange.getRequestURI().getRawQuery());
                cookie.set(exchange.getRequestHeaders().getFirst("Cookie"));
                var q = query.get();
                if (q.contains("layer_id=redirect")) {
                    exchange.getResponseHeaders().set("Location", "/wrong");
                    exchange.sendResponseHeaders(302, -1);
                    return;
                }
                long size = q.contains("layer_id=large") ? 104857633 : 40575984;
                exchange.getResponseHeaders().set("Content-Type", q.contains("layer_id=html") ? "text/html" : "image/tiff");
                exchange.sendResponseHeaders(200, q.contains("layer_id=oversize") ? (1L << 30) + 1 : size);
                if (q.contains("layer_id=short") || q.contains("layer_id=oversize")) return;
                try (OutputStream out = exchange.getResponseBody()) {
                    for (long left = size; left > 0; left -= chunk.length)
                        out.write(chunk, 0, (int)Math.min(chunk.length, left));
                }
            } catch (IOException ignored) { /* intentionally aborted test requests */ }
            finally { exchange.close(); }
        });
        server.start();
        try {
            String base = "http://127.0.0.1:" + server.getAddress().getPort();
            for (var id : new String[]{"medium","large"}) {
                long expected = id.equals("medium") ? 40575984 : 104857633;
                String variant = id.equals("medium") ? "layer" : "original";
                var actualHash = MessageDigest.getInstance("SHA-256");
                var expectedHash = MessageDigest.getInstance("SHA-256");
                for (long left = expected; left > 0; left -= chunk.length)
                    expectedHash.update(chunk, 0, (int)Math.min(chunk.length, left));
                try (var out = new DigestOutputStream(OutputStream.nullOutputStream(), actualHash)) {
                    long size = new RasterTransfer(base, "p", id, variant)
                            .writeTo(out, "other=unused; geospace_session=test-only", new AtomicBoolean(false));
                    require(size == expected && Arrays.equals(actualHash.digest(), expectedHash.digest()));
                    require(query.get().equals("project_id=p&layer_id=" + id +
                            (variant.equals("original") ? "&variant=original" : "")));
                    require("geospace_session=test-only".equals(cookie.get()));
                    System.out.println(id + ": " + size + " matching bytes");
                }
            }
            for (var id : new String[]{"redirect","html","short","oversize"}) {
                try {
                    new RasterTransfer(base, "p", id, "original").writeTo(OutputStream.nullOutputStream(), null, new AtomicBoolean());
                    throw new AssertionError("accepted " + id);
                } catch (IOException expected) { System.out.println(id + ": refused"); }
            }
            var cancel = new AtomicBoolean();
            var cancelOut = new OutputStream() {
                @Override public void write(int b) { throw new AssertionError("expected buffered write"); }
                @Override public void write(byte[] b, int off, int len) { cancel.set(true); }
            };
            try {
                new RasterTransfer(base, "p", "large", "original").writeTo(cancelOut, null, cancel);
                throw new AssertionError("ignored cancellation");
            } catch (java.io.InterruptedIOException expected) { System.out.println("mid-stream cancellation: passed"); }
        } finally { server.stop(0); }
    }
}
