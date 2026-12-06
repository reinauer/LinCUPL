/*
 * cli.c - options and output time shared by the command-line programs
 * (see cli.h)
 */
#include "cli.h"

#include "banner.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int cli_has_option(int argc, char **argv, const char *option)
{
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--") == 0) {
            break;
        }
        if (strcmp(argv[i], option) == 0) {
            return 1;
        }
    }
    return 0;
}

void cli_print_version(const char *tool)
{
    printf("%s %s %s\n", PROGRAM_NAME, PROGRAM_VERSION, tool);
}

int cli_version_option(int argc, char **argv, const char *tool)
{
    if (!cli_has_option(argc, argv, "--version") && !cli_has_option(argc, argv, "-V")) {
        return 0;
    }
    cli_print_version(tool);
    return 1;
}

/* SOURCE_DATE_EPOCH as a time, or -1 if it is unset or invalid. */
static int source_date_epoch(time_t *t)
{
    static int state;               /* 0: not read, 1: valid, 2: unset or invalid */
    static time_t value;
    if (state == 0) {
        const char *text = getenv("SOURCE_DATE_EPOCH");
        char *end = NULL;
        unsigned long long seconds = 0;
        state = 2;
        if (text != NULL && *text != '\0') {
            errno = 0;
            seconds = strtoull(text, &end, 10);
            if (text[0] >= '0' && text[0] <= '9' && *end == '\0' && errno == 0 &&
                (unsigned long long)(time_t)seconds == seconds && (time_t)seconds >= 0) {
                value = (time_t)seconds;
                state = 1;
            } else {
                fprintf(stderr, "SOURCE_DATE_EPOCH is not a number of seconds; using the current time\n");
            }
        }
    }
    if (state == 1) {
        *t = value;
    }
    return state == 1;
}

time_t cli_output_time(void)
{
    time_t t;
    if (source_date_epoch(&t)) {
        return t;
    }
    return time(NULL);
}

const char *cli_output_ctime(time_t t)
{
    static char text[32];
    time_t fixed;
    const struct tm *tm = source_date_epoch(&fixed) ? gmtime(&t) : localtime(&t);
    static const char days[7][4] = { "Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat" };
    static const char months[12][4] = { "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                                        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" };
    if (tm == NULL || tm->tm_wday < 0 || tm->tm_wday > 6 || tm->tm_mon < 0 || tm->tm_mon > 11) {
        return "Thu Jan  1 00:00:00 1970\n";
    }
    snprintf(text, sizeof(text), "%s %s %2d %02d:%02d:%02d %d\n", days[tm->tm_wday], months[tm->tm_mon],
             tm->tm_mday, tm->tm_hour, tm->tm_min, tm->tm_sec, tm->tm_year + 1900);
    return text;
}
