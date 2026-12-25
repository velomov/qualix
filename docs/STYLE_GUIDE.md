# Documentation style guide

The Qualix documentation uses ASD-STE100 Simplified Technical English (STE), Issue 9.
STE is a controlled language. It has a set of writing rules and a dictionary of approved words.
It helps all readers, and most of all the readers whose first language is not English.

This page is a summary of the rules that have the most effect on this documentation.
It does not replace the standard. To get a free copy, go to the
[ASD-STE100 website](https://asd-ste100.org/).

## Words

- Use a word with one meaning only, and use the same word for the same thing.
- Use the approved words of the STE dictionary, technical nouns, and technical verbs.
- Do not use more than three nouns together.
- Use American English spelling.
- Do not use contractions, slang, or Latin abbreviations.

Names from Qualix and its tools are technical nouns. Examples are *task*, *sink*, *parser*,
*event*, *report*, *gate*, `qualix.yaml`, and `needs`. Verbs for computer operations are technical
verbs. Examples are *install*, *run*, and *parse*.

## Sentences

- In a procedure, write a maximum of 20 words in each sentence.
- In a description, write a maximum of 25 words in each sentence.
- Write a maximum of six sentences in each paragraph.
- Use the active voice.
- Use the simple present, the simple past, or the simple future.
- Do not use the *-ing* form of a verb, unless it is part of a technical noun.
- Do not use semicolons.
- Use a list when a sentence has many items.

## Procedures

- Write each instruction as a command.
- Write one instruction in each sentence.
- If a condition applies, write it before the instruction.
- Give the risk when an instruction can cause damage or a loss of data.

## Example

| Not STE | STE |
|---|---|
| Sinks are opened before any task runs, so connection errors appear immediately. | Qualix opens the sinks before it starts the tasks. Thus, you see connection errors immediately. |
| Running the command manually may help when it's failing. | If the command fails, run it manually. |

## Pages that use STE

These pages use the rules on this page:

- the [home page](index.md)
- the [quick start](QUICKSTART.md)
- the [user guide](USER_GUIDE.md)
- the [configuration](CONFIGURATION.md)
- the introduction to the [standard plugins](plugins/index.md)
- this style guide.

The other pages are older than this guide. When you change one of their sections, write that
section in STE.

A person must do the STE check, because the build does not do it.
Use the dictionary in the standard to make sure that each word is approved.
