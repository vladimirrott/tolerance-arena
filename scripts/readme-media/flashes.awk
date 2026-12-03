# SPDX-License-Identifier: EUPL-1.2
# Count the sudden changes of brightness in a clip and refuse one that flashes faster than 3 Hz.
#
#   ffmpeg -v error -i clip.gif -vf signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=- \
#       -f null - | awk -f flashes.awk
#
# Input is that metadata text: a "pts_time:T" line and a "lavfi.signalstats.YAVG=V" line per frame,
# V being the mean luma of the frame (0 to 255). A transition is a change of at least `step`
# levels of mean luma (default 12, about 5 per cent) between two frames. A flash is a pair of
# opposing transitions, so three flashes in a second are six transitions in a second. The script
# prints the largest number of transitions that fall inside any one second (two transitions a full
# second apart are in different seconds; ffmpeg rounds its times to six digits, so the rule allows
# a millisecond) and exits 1 when it is above `limit` (default 6). A whole-frame mean is a stand-in for the area rule of the usual
# flash guidance: a flash that fills the frame moves it by far more than 12 levels. An input with
# fewer than two frames, or a luma line that has no time before it, exits 2: a check that read
# nothing cannot pass.
BEGIN {
    if (step == "") step = 12
    if (limit == "") limit = 6
    frames = 0
    transitions = 0
}
/pts_time:/ {
    t = $0
    sub(/^.*pts_time:/, "", t)
    now = t + 0
    timed = 1
}
/^lavfi\.signalstats\.YAVG=/ {
    value = $0
    sub(/^lavfi\.signalstats\.YAVG=/, "", value)
    value += 0
    if (!timed) {
        print "a luma line has no time before it: the check proves nothing"
        bad = 1
        exit 2
    }
    timed = 0
    if (frames > 0) {
        delta = value - previous
        if (delta < 0) delta = -delta
        if (delta >= step) {
            transitions++
            at[transitions] = now
        }
    }
    previous = value
    frames++
}
END {
    if (bad) exit 2
    if (frames < 2) {
        print "fewer than two frames were read: the check proves nothing"
        exit 2
    }
    worst = 0
    low = 1
    for (high = 1; high <= transitions; high++) {
        while (at[high] - at[low] >= 1 - 0.001) low++
        count = high - low + 1
        if (count > worst) worst = count
    }
    printf "flashes: %d transitions in the busiest second of %d frames (limit %d, step %g)\n", worst, frames, limit, step
    exit (worst > limit) ? 1 : 0
}
