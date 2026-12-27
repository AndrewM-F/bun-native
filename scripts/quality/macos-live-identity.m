// Verify a live owned child and exact executable path without emitting the path.
#import <Foundation/Foundation.h>
#import <libproc.h>
#import <sys/proc_info.h>
#import <unistd.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, const char *argv[]) {
  @autoreleasepool {
    if (argc != 4 || !getenv("GITHUB_ACTIONS") || strcmp(getenv("GITHUB_ACTIONS"), "true")) return 2;
    char *end = NULL;
    long pid = strtol(argv[1], &end, 10); if (!end || *end || pid <= 0 || pid > INT_MAX) return 2;
    long parent = strtol(argv[2], &end, 10); if (!end || *end || parent <= 0 || parent > INT_MAX) return 2;
    char expected[PATH_MAX], actual[PROC_PIDPATHINFO_MAXSIZE], resolved[PATH_MAX];
    if (!realpath(argv[3], expected)) return 2;
    struct proc_bsdinfo a = {0}, b = {0};
    if (proc_pidinfo((pid_t)pid, PROC_PIDTBSDINFO, 0, &a, sizeof(a)) != (int)sizeof(a) ||
        a.pbi_pid != (uint32_t)pid || a.pbi_ppid != (uint32_t)parent || a.pbi_uid != getuid() ||
        proc_pidpath((pid_t)pid, actual, sizeof(actual)) <= 0 || !realpath(actual, resolved) || strcmp(resolved, expected) ||
        proc_pidinfo((pid_t)pid, PROC_PIDTBSDINFO, 0, &b, sizeof(b)) != (int)sizeof(b) ||
        a.pbi_start_tvsec != b.pbi_start_tvsec || a.pbi_start_tvusec != b.pbi_start_tvusec || b.pbi_ppid != (uint32_t)parent ||
        b.pbi_uid != getuid() || proc_pidpath((pid_t)pid, actual, sizeof(actual)) <= 0 ||
        !realpath(actual, resolved) || strcmp(resolved, expected)) return 3;
    NSDictionary *result = @{@"pid": @(pid), @"parent": @(parent), @"startSec": @(a.pbi_start_tvsec), @"startUsec": @(a.pbi_start_tvusec), @"exactPathVerified": @YES};
    NSData *data = [NSJSONSerialization dataWithJSONObject:result options:0 error:NULL];
    if (!data || fwrite(data.bytes, 1, data.length, stdout) != data.length || fputc('\n', stdout) == EOF) return 4;
    return 0;
  }
}
