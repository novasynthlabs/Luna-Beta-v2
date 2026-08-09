Standby / waiting idle
======================

Default body loop:
  standing_idle.vrma   ← natural human standing idle (GitHub)

Fallback if VRMA fails to load:
  Procedural rest pose (arms hang at sides + soft breath)

Mouth / face expressions are separate (lip-sync + mood) and keep working
while the body idle plays.

To swap idle clips, drop another .vrma here and change IDLE_VRMA_URL in
viewer.html (or pass ?idle=/luna-static/anims/your.vrma).
