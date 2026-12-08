/*
 * tinyasr C API example.
 *
 * Build (from the project root):
 *   clang -O2 -I vendor/tinyasr/include examples/transcribe.c \
 *         vendor/tinyasr/target/release/libtinyasr.a -lpthread -lm -o bin/tinyasr-c
 *
 * Input is raw mono float32 PCM at 16 kHz (16,000 samples/s), as produced by:
 *   ffmpeg -i speech.mp3 -f f32le -ac 1 -ar 16000 speech.f32
 *
 * Usage:
 *   ./bin/tinyasr-c models/en-ru-uk.tzf models/silero_vad.onnx speech.f32 [en]
 *
 * Prints each decoded piece as the JSON array tinyasr returns: [{"text","start","end","join"},...]
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "tinyasr.h"

static unsigned char *slurp(const char *path, size_t *n) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "cannot open %s\n", path);
        return NULL;
    }
    fseek(f, 0, SEEK_END);
    long len = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (len <= 0) {
        fclose(f);
        return NULL;
    }
    unsigned char *buf = malloc((size_t)len);
    if (!buf || fread(buf, 1, (size_t)len, f) != (size_t)len) {
        free(buf);
        fclose(f);
        return NULL;
    }
    fclose(f);
    *n = (size_t)len;
    return buf;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "usage: %s model.tzf silero_vad.onnx audio.f32 [lang]\n", argv[0]);
        return 2;
    }

    size_t asr_len = 0, vad_len = 0;
    unsigned char *asr = slurp(argv[1], &asr_len);
    unsigned char *vad = slurp(argv[2], &vad_len);
    if (!asr || !vad) return 1;

    char err[256] = {0};
    tinyasr_models *m = tinyasr_load(asr, asr_len, vad, vad_len, err, sizeof err);
    free(asr);
    free(vad);
    if (!m) {
        fprintf(stderr, "tinyasr_load: %s\n", err);
        return 1;
    }
    fprintf(stderr, "tinyasr %u; languages:", tinyasr_version());
    for (uint32_t i = 0; i < tinyasr_lang_count(m); i++) fprintf(stderr, " %s", tinyasr_lang(m, i));
    fprintf(stderr, "\n");
    tinyasr_set_threads(m, 4);

    size_t pcm_len = 0;
    unsigned char *pcm_bytes = slurp(argv[3], &pcm_len);
    if (!pcm_bytes) {
        tinyasr_free(m);
        return 1;
    }
    const size_t n = pcm_len / sizeof(float);

    tinyasr_file *f = tinyasr_file_new(m, (const float *)pcm_bytes, n, argc > 4 ? argv[4] : NULL, 4);
    free(pcm_bytes);
    if (!f) {
        fprintf(stderr, "tinyasr_file_new failed\n");
        tinyasr_free(m);
        return 1;
    }

    const char *piece;
    while ((piece = tinyasr_file_next(f)) != NULL) {
        printf("%s\n", piece);
    }
    fprintf(stderr, "language: %s\n", tinyasr_file_lang(f));

    tinyasr_file_free(f);
    tinyasr_free(m);
    return 0;
}
