# Runtime 001 Hotfix 03
Based on verified HF02 source and tests. Simulation logic unchanged.
Scroll regions are at least viewport height to prevent short content shifting vertically. Action buttons use requested widths bounded by available space. Emergency Stop is outside both scrolling tabs. Explicit vertical scrollbar and dropdown arrow colors.
Tests cover top alignment, resizing, stop visibility and invocation on both tabs at 125–250% scale. Existing geometry assertions updated for the new control hierarchy. Native Windows visual acceptance remains pending; Tcl lifecycle issue is not addressed.
