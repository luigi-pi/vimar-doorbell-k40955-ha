/* Offline test of the MQTT command handling in on-device/vimarbridge.c.
 *
 * It includes the bridge source (main renamed), feeds hand-built MQTT PUBLISH packets through process_input() and
 * checks what the command handlers did. The point: a RETAINED "PRESS" must never act (the broker replays retained
 * messages on every subscribe, so it would fire again after each reconnect or reboot), a live one must, and the
 * retained log_level state must still be applied.
 *
 *     sh tests/run_bridge_retain.sh          (needs gcc and libbearssl-dev, or BEARSSL_INC/BEARSSL_LIB)
 */
#define main vimarbridge_main
#include "../on-device/vimarbridge.c"
#undef main

#include <sys/stat.h>

static int failures, checks;

#define CHECK(cond, ...) do { checks++; if (!(cond)) { failures++; printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)

static void publish(const char *topic, const char *payload, int retain)
{
    unsigned char pkt[512];
    size_t tl = strlen(topic), pl = strlen(payload), rl = 2 + tl + pl, n = 0;
    pkt[n++] = (unsigned char)(0x30 | (retain ? 1 : 0));          /* PUBLISH, QoS 0 */
    pkt[n++] = (unsigned char)rl;                                  /* all test packets are < 128 bytes */
    pkt[n++] = (unsigned char)(tl >> 8); pkt[n++] = (unsigned char)tl;
    memcpy(pkt + n, topic, tl); n += tl;
    memcpy(pkt + n, payload, pl); n += pl;
    memcpy(in, pkt, n); inlen = n;
    if (process_input() != 0) { failures++; printf("FAIL: process_input rejected %s\n", topic); }
    CHECK(inlen == 0, "packet for %s was not consumed", topic);
}

static int rdfd;

static int drain(char *out, size_t max)
{
    ssize_t r = read(rdfd, out, max);
    return r < 0 ? 0 : (int)r;
}

static int exists(const char *p) { struct stat st; return stat(p, &st) == 0; }

int main(void)
{
    char buf[16];
    int p[2];
    mkdir("/tmp/vb", 0755);
    unlink("/tmp/vb/reboot.want"); unlink("/tmp/vb/app.want");
    if (pipe(p)) return 2;
    rdfd = p[0]; pairfd_g = p[1];
    fcntl(rdfd, F_SETFL, O_NONBLOCK);
    cur_state = 0;                                                 /* idle, so the video switch is allowed */

    /* live commands act */
    publish("vimar/k40955/cmd/open_gate", "PRESS", 0);
    CHECK(drain(buf, sizeof buf) == 1 && buf[0] == 'G', "live open_gate must reach the relay");
    publish("vimar/k40955/cmd/answer_remote", "PRESS", 0);
    CHECK(drain(buf, sizeof buf) == 1 && buf[0] == 'R', "live answer_remote must reach the relay");
    publish("vimar/k40955/cmd/reboot", "PRESS", 0);
    CHECK(exists("/tmp/vb/reboot.want"), "live reboot must create the request file");
    unlink("/tmp/vb/reboot.want");

    /* retained commands never act */
    publish("vimar/k40955/cmd/open_gate", "PRESS", 1);
    CHECK(drain(buf, sizeof buf) == 0, "retained open_gate must be ignored");
    publish("vimar/k40955/cmd/answer_remote", "PRESS", 1);
    publish("vimar/k40955/cmd/end_remote", "PRESS", 1);
    publish("vimar/k40955/cmd/answer", "PRESS", 1);
    publish("vimar/k40955/cmd/hang_up", "PRESS", 1);
    CHECK(drain(buf, sizeof buf) == 0, "retained answer/hang_up/remote commands must be ignored");
    publish("vimar/k40955/cmd/reboot", "PRESS", 1);
    CHECK(!exists("/tmp/vb/reboot.want"), "retained reboot must be ignored");
    publish("vimar/k40955/cmd/video_hq", "PRESS", 1);
    CHECK(!exists("/tmp/vb/app.want"), "retained video_hq must be ignored");

    /* state is still applied when retained (HA publishes log_level with retain=1) */
    publish("vimar/k40955/cmd/log_level", "DEBUG", 1);
    CHECK(log_level == 3, "retained log_level must still be applied (got %d)", log_level);
    CHECK(drain(buf, sizeof buf) == 1 && buf[0] == '3', "log level must be forwarded to the relay");
    publish("vimar/k40955/cmd/log_level", "ERROR", 0);
    CHECK(log_level == 0, "live log_level must be applied (got %d)", log_level);
    drain(buf, sizeof buf);

    /* malformed payloads stay ignored, live or retained */
    publish("vimar/k40955/cmd/open_gate", "press", 0);
    publish("vimar/k40955/cmd/open_gate", "PRESSX", 0);
    publish("vimar/k40955/cmd/open_gate", "", 0);
    CHECK(drain(buf, sizeof buf) == 0, "wrong payloads must be ignored");

    /* a foreign topic is ignored */
    publish("other/k40955/cmd/open_gate", "PRESS", 0);
    CHECK(drain(buf, sizeof buf) == 0, "foreign topic must be ignored");

    unlink("/tmp/vb/reboot.want"); unlink("/tmp/vb/app.want");
    printf("%d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
