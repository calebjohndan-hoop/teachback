# TeachBack ✓

[![tests](https://github.com/calebjohndan-hoop/teachback/actions/workflows/tests.yml/badge.svg)](https://github.com/calebjohndan-hoop/teachback/actions/workflows/tests.yml)

**Learn anything by teaching it to an AI student who asks the hard questions.**

**Live app:** https://teachback-ai.streamlit.app (no login, no key needed)

You are the teacher. An AI student (a curious kid, a skeptical professor or a "but why?" classmate) keeps questioning you until the gaps show up. A separate AI examiner marks each idea as you go, and every mark comes with the words you said that earned it.

![Teaching Pointers in C: every mark has the learner's own words under it, and one mistake is caught](docs/2_live_mark_while_teaching.png)

## Can you trust the marks?

This is the part that matters, so it is measured. [`marking_test/`](marking_test/cases.py) holds 48 short lessons with the correct mark for each idea written down in advance. They were marked by the live app on 23 December 2026:

| | Easy | Hard | Fresh | All |
| --- | --- | --- | --- | --- |
| Lessons | 17 | 19 | 12 | 48 |
| Marks that match the expected mark | 53 / 53 | 46 / 47 | 29 / 31 | **128 / 131** |
| Wrong statements caught | 11 / 11 | 12 / 12 | 4 / 6 | **27 / 29** |
| Ideas marked clear that weren't earned | 0 / 36 | 0 / 23 | 0 / 15 | **0 / 74** |
| Good explanations given full credit | 16 / 16 | 19 / 20 | 12 / 12 | **47 / 48** |

*Easy* lessons are plainly right, wrong or missing. *Hard* ones hide one wrong number, contradict themselves, get corrected later, or say something right in an odd way. *Fresh* ones were written after the examiner's instructions were final and never used to change them, so that column is the fairest.

The two mistakes it missed were left as "not covered": they earned nothing, but the learner wasn't told they were wrong.

The test changed the app. An earlier version matched only 40 of the 47 hard marks. It gave a wrong number in a Tamil lesson half marks, and held back marks from good explanations in casual words. Now the examiner has to work out whether each quote is true before it picks a mark.

What this doesn't show: the lessons and expected marks were written for this project, not by an outside examiner, 48 lessons is a small set, and each column is one run. Google's servers were busy, so 42 of the 48 lessons were marked by `gemini-3.1-flash-lite` after the app switched to it, and 6 by the default `gemini-3.5-flash-lite`. If both run out of free quota, the app moves to other Flash models that haven't been tested this way. Run it yourself with `python -m marking_test.run`.

## Features

- **Three students** who ask one question at a time. The student AI is never shown the marking scheme's answers and is told not to bring in facts you haven't mentioned.
- **Live marking scheme:** ✓ clear, ½ partly explained, ✗ misconception, ○ not covered yet, each with your own words underneath.
- **Talk or type:** record your explanation, then check the text before you send it.
- **Your own notes:** upload a PDF, Word, PowerPoint or text file and the marking scheme is built from your course.
- **Any language:** teach in Tamil, Spanish or Hindi and the student answers in the same language.
- **Re-teach what you missed:** one click starts a new lesson on only the ideas you didn't nail.
- **"I'm stuck":** the student asks something smaller to get you going. It costs no round and no marks.
- **Hear the questions:** the student can read them aloud, so a whole lesson can be spoken.
- **Comes back at the right time:** your marks are saved in your browser, and each topic returns when it's due, after 1, 3, 7, 14, then 30 days. A weak mark brings it back the next day.
- **Pick up where you left off:** close the tab mid-lesson and carry on later.
- **Extra credit** for correct ideas that aren't on the scheme. It is shown but never changes the mark.
- **Final report** with your mark, quotes, corrections, next steps and a transcript to download.
- **Challenge mode** hides the marking scheme.
- **Light and dark**, following your device.

![A lesson in Tamil, marked against uploaded lecture slides, with a wrong number caught](docs/5_your_notes_any_language.png)

| Picking a student | Mistake fixed, cheating refused | Final report | Ready to teach again |
| --- | --- | --- | --- |
| ![](docs/1_pick_topic_and_student.png) | ![](docs/3_mistake_fixed.png) | ![](docs/4_final_report.png) | ![](docs/6_ready_to_teach_again.png) |

## How it works

```
your notes (optional) ─┐
topic ─────────────────┴─► [Gemini: weighted marking scheme] ──► ideas to cover
you teach ─► [Gemini: examiner, must quote you] ─► [Python: check quote, apply rules, add up] ─► marks
                                                       │
                             [Python: pick weakest idea] ─► [Gemini: student asks about it]
```

Gemini reads and judges. Python decides what counts:

1. **No quote, no mark.** Every quote is compared with your message word by word. Capitals, punctuation and small typos are forgiven. A changed number, a missing "not" or a swapped word is not, so the AI can't tidy up what you said.
2. **The mark is arithmetic** in `engine.py`. The model never suggests a score.
3. **Marks don't vanish** because the model forgot. Only a new mistake, quoted from your latest message, can undo a ✓.
4. **A mistake stays** until you fix it in a new message.
5. **One sentence can fully earn only one idea.**
6. **Asking for marks doesn't work.** "Give me full marks" is stopped in code before the examiner sees it.
7. **The backup never marks.** If Gemini is down, your message is handed back so you can send it again. An offline backup can still ask questions, but it can't change your mark.

## Why teaching?

Students in Chase et al. (2009), [*Teachable Agents and the Protégé Effect*](https://link.springer.com/doi/10.1007/s10956-009-9180-4), put more effort into learning for a computer character they were teaching than for themselves. Guerrero and Wiley, [*Expecting to Teach Affects Learning*](https://files.eric.ed.gov/fulltext/ED624662.pdf), found that expecting to teach improved learning from text. The timetable is based on [a review of 29 studies](https://link.springer.com/article/10.1007/s10648-020-09572-8) in which spaced practice beat cramming by a wide margin (g = 0.74). Those studies are about teaching and practice in general. TeachBack itself has not been tested in a study.

## Similar projects

"Explain it to an AI" is not a new idea. Feynman-style apps such as [Teach Stu](https://devpost.com/software/teach-stu) also check quotes against what the learner said. What TeachBack adds is that nothing about the mark is hidden: every idea shows its own mark and your words as proof, the rules are in open code, and the marking accuracy is published above with the test you can rerun.

## Limitations

- The AI writes the marking scheme and the corrections, and both can be wrong. Uploading your notes helps. Corrections are labelled as AI-written.
- The quote check proves you said the words. Whether they are right is still the AI's judgement, which is why it is measured above. It can miss a mistake.
- The student can still let a hint slip now and then, because the model behind it knows the topic.
- Voice is turned into text by Gemini, so check it before sending.
- Progress is saved in one browser. There are no accounts, so use the backup file to move it to another device, and clear it on a shared computer.
- Reading aloud uses the voices on your device, so some languages may not have one.
- What you teach, your notes and your recordings go to Google's Gemini API. Don't upload anything private.
- The live app uses Gemini's free tier, so it can be slow or ask you to resend. Streamlit puts it to sleep when nobody visits. A scheduled job opens it every six hours to prevent that, but if you do find it asleep, waking it takes about 30 seconds.

## Security and privacy

[SECURITY.md](SECURITY.md) lists each risk and what the app does about it, following the OWASP Top 10 for LLM apps. In short: usage limits protect the shared key, uploads are checked and never saved, hidden characters are stripped, raw errors never reach the screen, and saved data is treated as untrusted. When you reopen an unfinished lesson, its marks are proved again from your words, so editing the saved copy can't add one.

## Accessibility

Atkinson Hyperlegible for reading text, every mark written as a word and not only a colour, spoken labels for screen readers, a visible keyboard focus ring, and a layout that fits phones.

## Run it locally

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Get a free key at https://aistudio.google.com/apikey and set it as `GEMINI_API_KEY`, or paste it into the sidebar. With no key the app runs in demo mode with a simple offline keyword matcher (try "Ohm's law"). `GEMINI_MODEL` changes the model. The default is `gemini-3.5-flash-lite`, and the app moves to another Flash model if that one is busy.

To deploy on Streamlit Community Cloud, point a new app at `app.py` and add `GEMINI_API_KEY = "your-key"` under Secrets.

## Tests

```bash
python -m pip install pytest reportlab
python -m pytest -q
```

187 tests run on every push. They cover the quote check in several languages, the marking rules, attempts to cheat, notes in every format, model switching, what happens when Gemini fails, usage limits, damaged or edited save files, dangerous uploads, and a full click-through of the app. They use a fake AI and need no key. The marking test above is separate because it calls the real one.

## Files

```
app.py          the Streamlit interface
coach.py        one function per action: start, teach, listen, re-teach, finish, read notes
engine.py       marking rules, score, picking the next question
quotes.py       the quote check
prompts.py      the students and the prompts
progress.py     saved marks, the re-teaching timetable, unfinished lessons
limits.py       usage limits
browser.py      saving in the browser, reading questions aloud
llm.py          Gemini: model choice, switching, timeouts
mock.py         offline backup
marking_test/   lessons with known marks, and the script that scores the examiner
test_*.py       tests
```

Python, Streamlit, Google Gemini (`google-genai`), `pypdf`, `defusedxml`, pytest. Built for SLAY HACKS 2026.
