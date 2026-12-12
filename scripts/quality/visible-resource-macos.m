// Owned process-tree sampler; never injects input or records unrelated process data.
#import <Foundation/Foundation.h>
#import <libproc.h>
#import <mach/mach_time.h>
#import <sys/proc_info.h>
#import <sys/stat.h>
#import <sys/resource.h>
#import <time.h>
#import <unistd.h>
#include <fcntl.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

#define MAX_PIDS 4096
#define MAX_SAMPLES 256
#define MAX_OWNED 128
struct row { struct proc_bsdinfo info; bool owned; };

static bool private_path(const char *path) {
  const char *temp = getenv("RUNNER_TEMP");
  char base[PATH_MAX], parent[PATH_MAX], resolved[PATH_MAX];
  if (!temp || !realpath(temp, base) || !path || path[0] != '/' || strlen(path) >= sizeof(parent)) return false;
  strcpy(parent, path);
  char *slash = strrchr(parent, '/');
  if (!slash || !slash[1] || strcmp(slash + 1, ".") == 0 || strcmp(slash + 1, "..") == 0) return false;
  *slash = '\0';
  if (!realpath(parent, resolved)) return false;
  size_t n = strlen(base);
  return strncmp(resolved, base, n) == 0 && resolved[n] == '/';
}
static bool marker_exists(const char *path) {
  struct stat info;
  return lstat(path, &info) == 0 && S_ISREG(info.st_mode) && info.st_uid == getuid();
}
static bool create_marker(const char *path) {
  int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
  if (fd < 0) return false;
  return close(fd) == 0;
}
static NSString *identity(const struct proc_bsdinfo *info) {
  return [NSString stringWithFormat:@"%llu:%llu", (unsigned long long)info->pbi_start_tvsec, (unsigned long long)info->pbi_start_tvusec];
}
static NSString *counter(uint64_t value, mach_timebase_info_data_t base) {
  __uint128_t scaled = (__uint128_t)value * base.numer / base.denom;
  if (scaled > UINT64_MAX) return nil;
  return [NSString stringWithFormat:@"%llu", (unsigned long long)scaled];
}
static bool image_matches(pid_t pid, const char *expected) {
  char actual[PROC_PIDPATHINFO_MAXSIZE] = {0}, canonical[PATH_MAX] = {0};
  return proc_pidpath(pid, actual, sizeof(actual)) > 0 && realpath(actual, canonical) && strcmp(canonical, expected) == 0;
}
static NSDictionary *sample(pid_t root, NSString *rootStart, const char *rootImage,
                            pid_t host, NSString *hostStart, const char *hostImage,
                            NSString *phase, mach_timebase_info_data_t base) {
  uint64_t before = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
  pid_t pids[MAX_PIDS];
  int bytes = proc_listpids(PROC_ALL_PIDS, 0, pids, sizeof(pids));
  if (bytes <= 0 || bytes >= (int)sizeof(pids) || bytes % (int)sizeof(pid_t)) return nil;
  size_t count = (size_t)bytes / sizeof(pid_t);
  struct row *rows = calloc(count, sizeof(*rows));
  if (!rows) return nil;
  bool rootFound = false, hostFound = false;
  for (size_t i = 0; i < count; i++) {
    if (pids[i] <= 0) continue;
    struct proc_bsdinfo info = {0};
    if (proc_pidinfo(pids[i], PROC_PIDTBSDINFO, 0, &info, sizeof(info)) != (int)sizeof(info) || info.pbi_uid != getuid()) continue;
    rows[i].info = info;
    if ((pid_t)info.pbi_pid == root && [identity(&info) isEqualToString:rootStart]) { rows[i].owned = true; rootFound = true; }
    if ((pid_t)info.pbi_pid == host && [identity(&info) isEqualToString:hostStart]) hostFound = true;
  }
  if (!rootFound || !hostFound || !image_matches(root, rootImage) || !image_matches(host, hostImage)) { free(rows); return nil; }
  bool grew;
  do {
    grew = false;
    for (size_t i = 0; i < count; i++) {
      if (!rows[i].info.pbi_pid || rows[i].owned) continue;
      for (size_t j = 0; j < count; j++) {
        if (rows[j].owned && rows[i].info.pbi_ppid == rows[j].info.pbi_pid) { rows[i].owned = true; grew = true; break; }
      }
    }
  } while (grew);
  NSMutableArray *processes = [NSMutableArray array];
  bool hostOwned = false;
  for (size_t i = 0; i < count; i++) {
    if (!rows[i].owned) continue;
    struct proc_bsdinfo verify = {0};
    struct proc_taskinfo task = {0};
    pid_t pid = (pid_t)rows[i].info.pbi_pid;
    if (proc_pidinfo(pid, PROC_PIDTASKINFO, 0, &task, sizeof(task)) != (int)sizeof(task) ||
        proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &verify, sizeof(verify)) != (int)sizeof(verify) ||
        ![identity(&verify) isEqualToString:identity(&rows[i].info)] || verify.pbi_ppid != rows[i].info.pbi_ppid || verify.pbi_uid != getuid()) { free(rows); return nil; }
    NSString *user = counter(task.pti_total_user, base), *system = counter(task.pti_total_system, base);
    if (!user || !system) { free(rows); return nil; }
    if (pid == host) hostOwned = true;
    if (processes.count >= MAX_OWNED) { free(rows); return nil; }
    [processes addObject:@{ @"pid": @(pid), @"parent": @(verify.pbi_ppid), @"created": identity(&verify),
                            @"rssBytes": @(task.pti_resident_size), @"userNs": user, @"systemNs": system }];
  }
  free(rows);
  if (!hostOwned || !image_matches(root, rootImage) || !image_matches(host, hostImage)) return nil;
  uint64_t after = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
  return @{ @"phase": phase, @"monotonicNs": [NSString stringWithFormat:@"%llu", (unsigned long long)after],
            @"scanDurationNs": [NSString stringWithFormat:@"%llu", (unsigned long long)(after-before)], @"processes": processes };
}
int main(int argc, const char *argv[]) {
  @autoreleasepool {
    if (!getenv("GITHUB_ACTIONS") || strcmp(getenv("GITHUB_ACTIONS"), "true") != 0) return 2;
    if (argc == 3 && strcmp(argv[1], "--identity") == 0) {
      char *end = NULL;
      long target = strtol(argv[2], &end, 10);
      if (!end || *end || target <= 0 || target > INT_MAX) return 2;
      struct proc_bsdinfo info = {0};
      char image[PROC_PIDPATHINFO_MAXSIZE] = {0}, resolved[PATH_MAX] = {0};
      if (proc_pidinfo((pid_t)target, PROC_PIDTBSDINFO, 0, &info, sizeof(info)) != (int)sizeof(info) || info.pbi_uid != getuid() || proc_pidpath((pid_t)target, image, sizeof(image)) <= 0 || !realpath(image, resolved)) return 3;
      NSData *data = [NSJSONSerialization dataWithJSONObject:@{@"pid": @(target), @"parent": @(info.pbi_ppid), @"created": identity(&info), @"image": [NSString stringWithUTF8String:resolved]} options:0 error:NULL];
      if (!data || fwrite(data.bytes, 1, data.length, stdout) != data.length || fputc('\n', stdout) == EOF) return 3;
      return 0;
    }
    if (argc != 13) return 2;
    for (int i = 7; i < argc; i++) if (!private_path(argv[i])) return 2;
    char *end = NULL;
    long root = strtol(argv[1], &end, 10); if (!end || *end || root <= 0 || root > INT_MAX) return 2;
    long host = strtol(argv[4], &end, 10); if (!end || *end || host <= 0 || host > INT_MAX) return 2;
    NSString *rootStart = [NSString stringWithUTF8String:argv[2]], *hostStart = [NSString stringWithUTF8String:argv[5]];
    char rootImage[PATH_MAX], hostImage[PATH_MAX];
    if (!rootStart || !hostStart || !realpath(argv[3], rootImage) || !realpath(argv[6], hostImage)) return 2;
    mach_timebase_info_data_t base = {0};
    if (mach_timebase_info(&base) != KERN_SUCCESS || base.denom == 0) return 3;
    int fd = open(argv[7], O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (fd < 0) return 3;
    FILE *log = fdopen(fd, "w"); if (!log) { close(fd); return 3; }
    bool interaction = false;
    uint64_t samplingStart = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    for (int i = 0; i < MAX_SAMPLES; i++) {
      @autoreleasepool {
        bool trigger = marker_exists(argv[9]);
        NSDictionary *record = sample((pid_t)root, rootStart, rootImage, (pid_t)host, hostStart, hostImage, trigger ? @"interaction" : @"idle", base);
        NSData *data = record ? [NSJSONSerialization dataWithJSONObject:record options:0 error:NULL] : nil;
        if (!data || fwrite(data.bytes, 1, data.length, log) != data.length || fputc('\n', log) == EOF || fflush(log) != 0) { fclose(log); return 4; }
        if (i == 0 && !create_marker(argv[8])) { fclose(log); return 4; }
        if (trigger && !interaction) { interaction = true; if (!create_marker(argv[10])) { fclose(log); return 4; } }
        if (marker_exists(argv[11])) {
          uint64_t samplingEnd = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
          struct rusage usage = {0};
          if (!interaction || getrusage(RUSAGE_SELF, &usage) != 0) { fclose(log); return 4; }
          NSDictionary *meta = @{@"samples": @(i + 1), @"wallNs": [NSString stringWithFormat:@"%llu", (unsigned long long)(samplingEnd - samplingStart)],
            @"userUs": [NSString stringWithFormat:@"%llu", (unsigned long long)usage.ru_utime.tv_sec * 1000000 + (unsigned long long)usage.ru_utime.tv_usec],
            @"systemUs": [NSString stringWithFormat:@"%llu", (unsigned long long)usage.ru_stime.tv_sec * 1000000 + (unsigned long long)usage.ru_stime.tv_usec],
            @"machNumer": @(base.numer), @"machDenom": @(base.denom)};
          NSData *encoded = [NSJSONSerialization dataWithJSONObject:meta options:0 error:NULL];
          int metaFd = open(argv[12], O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
          if (!encoded || metaFd < 0) { if (metaFd >= 0) close(metaFd); fclose(log); return 4; }
          ssize_t written = write(metaFd, encoded.bytes, encoded.length);
          int closed = close(metaFd);
          bool ok = written == (ssize_t)encoded.length && closed == 0;
          fclose(log);
          return ok ? 0 : 4;
        }
        struct timespec pause = { .tv_sec = 0, .tv_nsec = 100000000 };
        nanosleep(&pause, NULL);
      }
    }
    fclose(log);
    return 5;
  }
}
