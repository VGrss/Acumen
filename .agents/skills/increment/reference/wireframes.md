# Wireframes

Detail for the `## Wireframes` section of an increment (Big only).

## Rules

- **BEFORE:** the screen(s) as they exist today, or their absence, so the gap is visible.
- **AFTER:** the screen(s) once shipped, in the order the persona encounters them.
- **JTBD per screen:** what the persona is trying to accomplish on that screen, in their words. The wireframe shows layout; the JTBD line explains why the screen exists and is the test for every element on it.
- **Modify before you add.** Changing an existing screen beats a new one. For a net-new surface, justify in one line why the existing one couldn't carry the job.
- **≤ 7 interactive elements per screen** (fields, buttons, filters, tabs, menus). Over the cap means more than one job: split or cut.
- **One primary action per screen.** Everything else looks secondary.
- **No settings as a fallback.** If two behaviors are plausible, pick one and say why. A toggle is a deferred decision.
- **Cut list.** Under the AFTER wireframes, name what you kept off the screen and why.
- **DESIGN.md tokens.** Name the token (`button-primary`, `card-elevated`) instead of describing styles. Compose new surfaces from existing tokens; flag any net-new token.

## Format

```
BEFORE — [Screen Name]
JTBD: [What the persona is trying to get done here]
+------------------------------------------+
|  [Screen Name]                           |
|  [Layout elements with labels]           |
+------------------------------------------+

AFTER — [Screen Name]  (step 1 of N)
JTBD: [What the persona is trying to get done here]
+------------------------------------------+
|  [Screen Name]                           |
|  [Layout elements with labels]           |
+------------------------------------------+
```

## Annotate each screen

- What the eye is drawn to first.
- The primary action.
- What is shown vs. hidden.
- The action that moves the persona to the next screen.
