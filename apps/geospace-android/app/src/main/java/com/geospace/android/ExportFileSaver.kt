package com.geospace.android

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import androidx.core.content.FileProvider
import java.io.File
import java.io.FileOutputStream
import java.io.OutputStream

data class SavedExport(
    val uri: Uri,
    val displayPath: String,
    val mimeType: String,
    val sizeBytes: Long
)

object ExportFileSaver {
    private const val MAX_EXPORT_BYTES = 32 * 1024 * 1024

    fun saveBase64Export(
        context: Context,
        rawFilename: String,
        rawMimeType: String,
        base64Data: String
    ): SavedExport {
        val safeName = PairingConfig.sanitizeFileName(rawFilename)
        val mimeType = rawMimeType.trim().ifEmpty { "application/octet-stream" }
        val payload = base64Data.substringAfter(";base64,", base64Data).trim()
        val bytes = try {
            Base64.decode(payload, Base64.DEFAULT)
        } catch (_: IllegalArgumentException) {
            throw IllegalArgumentException("导出数据 Base64 解码失败")
        }
        if (bytes.size > MAX_EXPORT_BYTES) {
            throw IllegalArgumentException("导出文件超过 32 MiB 限制")
        }

        return write(context, safeName, mimeType) { out -> out.write(bytes); bytes.size.toLong() }
    }

    /** Publish only a complete file; failed or cancelled writes never replace an existing export. */
    fun write(context: Context, safeName: String, mimeType: String, writer: (OutputStream) -> Long): SavedExport {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = context.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                put(MediaStore.Downloads.MIME_TYPE, mimeType)
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/GeoSpace")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("无法创建系统下载文件")
            try {
                val size = resolver.openOutputStream(uri)?.use(writer) ?: throw IllegalStateException("无法写入系统下载目录")
                val clearPending = ContentValues().apply {
                    put(MediaStore.Downloads.IS_PENDING, 0)
                }
                check(resolver.update(uri, clearPending, null, null) > 0) { "无法发布系统下载文件" }
                return SavedExport(
                    uri = uri,
                    displayPath = "Download/GeoSpace/$safeName",
                    mimeType = mimeType,
                    sizeBytes = size
                )
            } catch (err: Exception) {
                try { resolver.delete(uri, null, null) } catch (_: Exception) {}
                throw err
            }
        }

        // Both roots are confined to the existing FileProvider paths. Reserve a new file
        // before writing: a cancelled transfer must not truncate yesterday's field data.
        val external = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS)
        val outDir = if (external != null) File(external, "GeoSpace") else File(context.cacheDir, "exports")
        if (!outDir.isDirectory && !outDir.mkdirs()) error("无法创建下载目录")
        val template = File(outDir, safeName)
        val extension = template.extension.let { if (it.isEmpty()) "" else ".$it" }
        val outFile = (0..9999).asSequence().map {
            if (it == 0) template else File(outDir, "${template.nameWithoutExtension} ($it)$extension")
        }.firstOrNull { it.createNewFile() } ?: error("请更改文件名后重试")
        try {
            val size = FileOutputStream(outFile).use(writer)
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", outFile)
            return SavedExport(uri, "GeoSpace/${outFile.name}", mimeType, size)
        } catch (err: Exception) {
            outFile.delete()
            throw err
        }
    }
}
