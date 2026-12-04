/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Dynamic real-time Bayer frame injection for Nikon Z8 QEMU 11.1.1.
 *
 * Allows replacing the static NZ9RAW1 color-bar Bayer input at runtime without
 * restarting QEMU via either:
 *   1) Shared-memory seqlock ring (-machine bayer-live=<shm_path>):
 *      64-byte header (magic "NZ8B") + packed LE uint16 RGGB samples.
 *      Host tools (bayer_feed.py) convert any PNG/JPG/NEF/video/webcam frame
 *      to linear 12/14-bit RGGB and bump seq; QEMU picks it up on the next frame.
 *   2) Runtime QMP file hot-swap (qom-set /machine bayer-live-file <raw_path>):
 *      Loads a standard 32-byte-header NZ9RAW1 file atomically into raw_pixels.
 */
#ifndef NIKON_Z8_DYNAMIC_BAYER_H
#define NIKON_Z8_DYNAMIC_BAYER_H

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdint.h>
#include <string.h>

#define NIKON_BAYER_LIVE_MAGIC   0x42385A4Eu /* "NZ8B" */
#define NIKON_BAYER_LIVE_VERSION 1u
#define NIKON_BAYER_LIVE_HDR_SIZE 64u
#define NIKON_BAYER_LIVE_MAX_BYTES (16u * 1024u * 1024u)

typedef struct NikonBayerLiveHeader {
    uint32_t magic;
    uint32_t version;
    uint32_t seq;           /* even = stable, odd = writer updating */
    uint32_t width;
    uint32_t height;
    uint32_t black;
    uint32_t white;
    uint32_t pattern;       /* 0 = RGGB */
    uint64_t frame_id;
    uint64_t host_ns;
    uint64_t reserved[2];
} NikonBayerLiveHeader;

typedef struct NikonBayerLive {
    char *shm_path;
    int fd;
    uint8_t *map;
    size_t map_size;
    uint32_t last_seq;
    uint64_t shm_reloads;
    uint64_t file_reloads;
    uint64_t last_frame_id;
    unsigned last_width;
    unsigned last_height;
    unsigned last_black;
    unsigned last_white;
    char *last_source;
    bool failed;
} NikonBayerLive;

static void nikon_bayer_live_close(NikonBayerLive *b)
{
    if (!b) {
        return;
    }
    if (b->map && b->map != MAP_FAILED) {
        munmap(b->map, b->map_size);
    }
    b->map = NULL;
    b->map_size = 0;
    if (b->fd >= 0) {
        close(b->fd);
    }
    b->fd = -1;
}

static bool nikon_bayer_live_try_map(NikonBayerLive *b)
{
    if (!b || !b->shm_path || !b->shm_path[0]) {
        return false;
    }
    if (b->map && b->map != MAP_FAILED) {
        return true;
    }
    int fd = open(b->shm_path, O_RDONLY);
    if (fd < 0) {
        return false;
    }
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < (off_t)NIKON_BAYER_LIVE_HDR_SIZE ||
        (size_t)st.st_size > NIKON_BAYER_LIVE_HDR_SIZE + NIKON_BAYER_LIVE_MAX_BYTES) {
        close(fd);
        return false;
    }
    void *ptr = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_SHARED, fd, 0);
    if (ptr == MAP_FAILED) {
        close(fd);
        return false;
    }
    b->fd = fd;
    b->map = (uint8_t *)ptr;
    b->map_size = (size_t)st.st_size;
    b->failed = false;
    return true;
}

/* Refresh *dst_pixels in place if shm_path has a newer stable frame.
 * Fast path: single atomic load when unchanged. */
static bool nikon_bayer_live_refresh(NikonBayerLive *b, NikonRawPixels **dst_pixels)
{
    if (!b || !b->shm_path || !b->shm_path[0] || !dst_pixels) {
        return false;
    }
    if (!nikon_bayer_live_try_map(b)) {
        return false;
    }
    const NikonBayerLiveHeader *hdr = (const NikonBayerLiveHeader *)b->map;
    uint32_t seq1 = __atomic_load_n(&hdr->seq, __ATOMIC_ACQUIRE);
    if (seq1 == 0 || (seq1 & 1u) || seq1 == b->last_seq) {
        return false;
    }

    uint32_t magic = hdr->magic;
    uint32_t ver = hdr->version;
    uint32_t w = hdr->width;
    uint32_t h = hdr->height;
    uint32_t black = hdr->black;
    uint32_t white = hdr->white;
    uint64_t frame_id = hdr->frame_id;
    size_t sample_bytes = (size_t)w * (size_t)h * 2u;

    if (magic != NIKON_BAYER_LIVE_MAGIC || ver != NIKON_BAYER_LIVE_VERSION ||
        !w || !h || ((w | h) & 1u) || w > NIKON_RAW_MAX_DIMENSION ||
        h > NIKON_RAW_MAX_DIMENSION || black >= white || white > 65535u ||
        sample_bytes > b->map_size - NIKON_BAYER_LIVE_HDR_SIZE) {
        return false;
    }

    /* Copy samples out and verify seqlock stability before committing. */
    g_autofree uint8_t *copy = g_malloc(sample_bytes);
    memcpy(copy, b->map + NIKON_BAYER_LIVE_HDR_SIZE, sample_bytes);

    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    uint32_t seq2 = __atomic_load_n(&hdr->seq, __ATOMIC_ACQUIRE);
    if (seq2 != seq1) {
        return false; /* Writer updated mid-copy; retry next frame. */
    }

    /* Fast in-place update when geometry & range match current NikonRawPixels. */
    NikonRawPixels *cur = *dst_pixels;
    if (cur && cur->width == w && cur->height == h &&
        cur->white == white && b->last_black == black && b->last_white == white) {
        size_t count = (size_t)w * (size_t)h;
        for (size_t i = 0; i < count; i++) {
            cur->samples[i] = lduw_le_p(copy + i * 2u);
        }
    } else {
        NikonRawPixels *fresh = nikon_raw_pixels_new(copy, w, h, black, white);
        if (!fresh) {
            return false;
        }
        nikon_raw_pixels_free(cur);
        *dst_pixels = fresh;
    }

    b->last_seq = seq1;
    b->shm_reloads++;
    b->last_frame_id = frame_id;
    b->last_width = w;
    b->last_height = h;
    b->last_black = black;
    b->last_white = white;
    g_free(b->last_source);
    b->last_source = g_strdup(b->shm_path);
    return true;
}

/* Load a standard NZ9RAW1 file at runtime into *dst_pixels. */
static bool nikon_bayer_live_load_file(NikonBayerLive *b, const char *path,
                                       NikonRawPixels **dst_pixels, Error **errp)
{
    if (!path || !path[0]) {
        error_setg(errp, "bayer-live-file requires a non-empty path");
        return false;
    }
    g_autofree char *raw = NULL;
    gsize raw_len = 0;
    GError *gerr = NULL;
    if (!g_file_get_contents(path, &raw, &raw_len, &gerr)) {
        error_setg(errp, "bayer-live-file read failed: %s", gerr->message);
        g_error_free(gerr);
        return false;
    }
    if (raw_len < 32 || memcmp(raw, "NZ9RAW1", 8) != 0) {
        error_setg(errp, "bayer-live-file must start with NZ9RAW1 header");
        return false;
    }
    uint32_t w = ldl_le_p(raw + 8);
    uint32_t h = ldl_le_p(raw + 12);
    uint32_t black = ldl_le_p(raw + 20);
    uint32_t white = ldl_le_p(raw + 24);
    if ((uint64_t)w * h * 2u + 32u != raw_len) {
        error_setg(errp, "bayer-live-file size mismatch for %ux%u", w, h);
        return false;
    }
    NikonRawPixels *fresh = nikon_raw_pixels_new((const uint8_t *)raw + 32, w, h, black, white);
    if (!fresh) {
        error_setg(errp, "bayer-live-file rejected invalid geometry/range (%ux%u, %u..%u)",
                   w, h, black, white);
        return false;
    }
    nikon_raw_pixels_free(*dst_pixels);
    *dst_pixels = fresh;
    b->file_reloads++;
    b->last_width = w;
    b->last_height = h;
    b->last_black = black;
    b->last_white = white;
    g_free(b->last_source);
    b->last_source = g_strdup(path);
    fprintf(stderr, "Z8_BAYER_LIVE loaded file=%s geometry=%ux%u range=%u..%u reloads=%" PRIu64 "\n",
            path, w, h, black, white, b->file_reloads);
    return true;
}

static char *nikon_bayer_live_state_json(const NikonBayerLive *b, const NikonRawPixels *cur)
{
    unsigned w = cur ? cur->width : b->last_width;
    unsigned h = cur ? cur->height : b->last_height;
    return g_strdup_printf(
        "{\"shm_path\":\"%s\",\"mapped\":%s,\"seq\":%u,\"shm_reloads\":%" PRIu64
        ",\"file_reloads\":%" PRIu64 ",\"frame_id\":%" PRIu64
        ",\"width\":%u,\"height\":%u,\"black\":%u,\"white\":%u,\"last_source\":\"%s\"}",
        b->shm_path ? b->shm_path : "",
        (b->map && b->map != MAP_FAILED) ? "true" : "false",
        b->last_seq, b->shm_reloads, b->file_reloads, b->last_frame_id,
        w, h, b->last_black, cur ? cur->white : b->last_white,
        b->last_source ? b->last_source : "");
}

#endif /* NIKON_Z8_DYNAMIC_BAYER_H */
