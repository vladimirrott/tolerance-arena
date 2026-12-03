# length: 18
# Clip 1, the core story (issue 57). Each command is typed into a real shell and runs for real in a
# clean working directory with a fixed PATH. The wait for each result sits between Hide and Show,
# so the recording skips it and the caption says "waiting cut". build.sh runs core-story.setup
# first and checks core-story.expect against the terminal text afterwards.
#
# The colours are the dark tokens of web/src/theme/tokens.css (design.md): tinted neutrals, the
# gap colour for blue and the violation colour for red. The terminal is 960 by 560 px, the size of
# the GIF: a larger canvas makes vhs miss frames on a busy machine and the clip comes out shorter.
Require arena

Output master.mp4
Output master.txt

Set Shell "bash"
Set Width 960
Set Height 560
Set FontSize 14
Set Padding 20
Set TypingSpeed 25ms
Set Framerate 15
Set CursorBlink false
Set WaitTimeout 180s
Set Theme { "name": "tolerance-arena", "black": "#101418", "red": "#ff7a70", "green": "#a7b0ba", "yellow": "#a7b0ba", "blue": "#4cc2ff", "magenta": "#a7b0ba", "cyan": "#4cc2ff", "white": "#e6eaef", "brightBlack": "#2b333d", "brightRed": "#ff7a70", "brightGreen": "#a7b0ba", "brightYellow": "#a7b0ba", "brightBlue": "#4cc2ff", "brightMagenta": "#a7b0ba", "brightCyan": "#4cc2ff", "brightWhite": "#e6eaef", "background": "#101418", "foreground": "#e6eaef", "selection": "#2b333d", "cursor": "#e6eaef" }

Sleep 500ms

# Four grid angles: no failure found, and the output says what was sampled.
Type "arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2"
Sleep 400ms
Enter
Hide
Wait+Screen /campaign_conclusion: no_failure_found/
Wait+Line /^\$$/
Show
Sleep 3s
Ctrl+L
Sleep 200ms

# A bounded search of 12 evaluations finds the 0.8 mm gap at 45 degrees.
Type "arena search --spec mechanism.yaml --budget 12 --seed 42 --output bundle"
Sleep 400ms
Enter
Hide
Wait+Screen /conclusion: failure_found/
Wait+Line /^\$$/
Show
Sleep 4s
Ctrl+L
Sleep 200ms

# Replay of the stored bundle in a fresh process: no model code and no key in the environment.
Type "arena replay bundle"
Sleep 400ms
Enter
Hide
Wait+Screen /replay: match/
Wait+Line /^\$$/
Show
Sleep 2500ms
