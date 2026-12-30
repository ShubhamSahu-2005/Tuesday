---
name: brief
description: Turns a rambling message from anyone into a precise brief in the project's own terms. Use only when the user types /brief.
argument-hint: "<any text, or a pasted message>"
allowed-tools: Read(${CLAUDE_PLUGIN_ROOT}/**)
disable-model-invocation: true
---

# Brief

The message: `$ARGUMENTS`

If the repository has no factory/ folder, tell the user to type `/factory setup` first, and stop.
If the message is empty, ask the user to paste it, and stop.

1. Read ${CLAUDE_PLUGIN_ROOT}/skills/factory/references/brief.md and follow it, from Translate to Confirm.
2. Show the confirmed brief, then the line to start the work: `/factory <the brief's title>`, or `/factory bug <title>` for a fault. In this conversation the factory reuses the confirmed brief, so nothing is asked twice.

Start no agent, open no job and change no code.
