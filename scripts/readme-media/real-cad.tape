# length: 19
# Clip 2, real CAD (issue 57). A STEP file of two solids, a sidecar that names the joint, the
# deviation and the 1.5 mm requirement, and the three commands of docs/bring-your-own-step.md:
# validate loads the sidecar and measures nothing, search spends 100 evaluations of the real
# OCCT kernel and finds a pose below the requirement, replay measures that stored pose again in a
# fresh process. Each command is typed into a real shell in a clean working directory with a fixed
# PATH. The wait for each result sits between Hide and Show, so the recording skips it and the
# caption says "waiting cut". build.sh runs real-cad.setup first (it copies the sample files
# there) and checks real-cad.expect against the terminal text afterwards.
#
# The colours are the dark tokens of web/src/theme/tokens.css (design.md), as in core-story. The
# terminal is 960 by 640 px, the size of the GIF, at font size 13 so the 36 lines of the search
# output stay on screen.
Require arena

Output master.mp4
Output master.txt

Set Shell "bash"
Set Width 960
Set Height 640
Set FontSize 13
Set Padding 20
Set TypingSpeed 20ms
Set Framerate 15
Set CursorBlink false
Set WaitTimeout 180s
Set Theme { "name": "tolerance-arena", "black": "#101418", "red": "#ff7a70", "green": "#a7b0ba", "yellow": "#a7b0ba", "blue": "#4cc2ff", "magenta": "#a7b0ba", "cyan": "#4cc2ff", "white": "#e6eaef", "brightBlack": "#2b333d", "brightRed": "#ff7a70", "brightGreen": "#a7b0ba", "brightYellow": "#a7b0ba", "brightBlue": "#4cc2ff", "brightMagenta": "#a7b0ba", "brightCyan": "#4cc2ff", "brightWhite": "#e6eaef", "background": "#101418", "foreground": "#e6eaef", "selection": "#2b333d", "cursor": "#e6eaef" }

Sleep 500ms

# The sidecar and its STEP file load; nothing is measured yet.
Type "arena assembly validate latch-hook.assembly.yaml"
Sleep 400ms
Enter
Hide
Wait+Screen /Nothing was measured/
Wait+Line /^\$$/
Show
Sleep 3500ms
Ctrl+L
Sleep 200ms

# A bounded search of 100 evaluations finds poses below 1.5 mm and writes a bundle.
Type "arena assembly search --sidecar latch-hook.assembly.yaml --output bundle"
Sleep 400ms
Enter
Hide
Wait+Screen /bundle: bundle/
Wait+Line /^\$$/
Show
Sleep 5s
Ctrl+L
Sleep 200ms

# Replay of the stored bundle in a fresh process: the same pose, the same gap.
Type "arena assembly replay bundle"
Sleep 400ms
Enter
Hide
Wait+Screen /replay: match/
Wait+Line /^\$$/
Show
Sleep 3500ms
