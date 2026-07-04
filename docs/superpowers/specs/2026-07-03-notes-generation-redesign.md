# Notes Generation Redesign: Budget + Premium Approaches

## Problem

Current notes generation sends slide images to a vision model and produces notes purely from visual content. This misses:
- Verbal explanations, examples, and emphasis from the speaker
- Context and narrative flow only present in speech
- Correct positioning of content (slides are static snapshots, not the full story)

The result reads like "slide descriptions" rather than "lecture notes."

## Solution

Two generation approaches, selectable by the user:

1. **Budget** — transcript-driven notes with OCR-extracted slide text for context. One LLM call, cheap, fast.
2. **Premium** — two-pass: vision extraction of formulas/diagrams from slides, then fusion with transcript. Higher fidelity for math-heavy content.

Both produce the same output format: markdown with `![Slide N](filename.png)` embedded at correct positions.

## Shared Infrastructure

### Inputs (from existing app data per job)

| File | Content |
|------|---------|
| `transcript.json` | `{source, language, segments: [{start, end, text}]}` |
| `slide_NNN_Ts.png` | Keyframe images at known timestamps |
| `pipeline_checkpoint.json` | Metadata including keyframe list |

### Slide-Transcript Alignment

Each slide has a timestamp extracted from its filename (e.g., `slide_003_109.00s.png` → 109s). The time window for a slide is `[slide_N.timestamp, slide_N+1.timestamp)`, with the last slide running to the end of the transcript.

Transcript segments (~3-8s each, one sentence) are assigned to the slide whose time window contains their `start` time.

### Backend Dispatch

Same as current `engine/notes_generator.py`:
- CLI agents: claude-cli (with `--tools Read`), codex-cli
- API backends: anthropic, openai, openrouter

CLI agents can read image files from paths. API backends receive images as base64.

### OCR

Reuse `engine/pipeline/ocr/` — Apple Vision on macOS, tesseract fallback. Run at generation time on each slide image. Returns text strings per slide.

## Approach 1: Budget ("Transcript-Anchored")

### Pipeline

```
transcript.json ─┐
                 ├─→ align by timestamp ─→ build prompt ─→ LLM call ─→ notes.md
slides → OCR ───┘
```

### Prompt Structure

```
System prompt:
  You are an expert lecture note-taker. Generate comprehensive markdown notes
  from the lecture transcript below. The transcript is the primary content source.
  
  For each section, embed the corresponding slide image using the exact filename
  provided. Use OCR text from slides to capture formulas, diagrams, or text that
  the speaker references but doesn't fully verbalize.
  
  Output format: markdown with LaTeX math ($...$ inline, $$...$$ display).

Content (per slide section):
  --- Slide 1 at 0:07 [slide_000_7.00s.png] ---
  OCR text: "Bias and Variance, deeplearning.ai, Andrew Ng"
  
  Transcript [0:00 - 0:36]:
  "I've noticed that almost all the really good ML practitioners tend to have
  a very sophisticated understanding of bias and variance. Bias and variance
  are one of those concepts that's easy to learn but difficult to master..."
  
  --- Slide 2 at 0:36 [slide_001_36.00s.png] ---
  OCR text: "High bias, Just right, High variance, x1, x2"
  
  Transcript [0:36 - 1:49]:
  "Let me now show you what bias and variance looks like..."
```

### Characteristics

- **Cost:** One LLM call. ~10-15K input tokens (transcript + OCR).
- **Speed:** OCR (~2s) + one LLM call ≈ same as current.
- **Math quality:** Limited by OCR accuracy. Good for text; formulas may be approximate.
- **Best for:** Text-heavy lectures, podcasts with slides, budget-conscious users.

## Approach 2: Premium ("Vision + Transcript Fusion")

### Pipeline

```
Pass 1:                          Pass 2:
slides ─→ vision LLM ─→         structured extractions ─┐
           structured             transcript.json ────────┼─→ text LLM ─→ notes.md
           extraction             slide filenames ────────┘
```

### Pass 1: Vision Extraction

All slides sent in a single call (vision-capable model required). Extracts structured content.

**Prompt:**
```
System prompt:
  Extract structured content from each lecture slide. For each slide output:
  - title: visible title/header text
  - text: key bullet points and text content
  - formulas: ALL mathematical expressions as LaTeX (use $$...$$ for display math, $...$ for inline)
  - diagrams: description of charts, graphs, or visual elements
  
  Be precise with formulas — reproduce them exactly as shown.

[Slide images with timestamps]
```

**Output format (structured text, not JSON — easier for CLI agents):**
```
### Slide 1 (0:07) [slide_000_7.00s.png]
title: Setting Up Your ML Application: Bias/Variance
text: deeplearning.ai, Andrew Ng
formulas: (none)
diagrams: Course logo

### Slide 3 (1:49) [slide_003_109.00s.png]
title: Bias and Variance
text: High bias (underfitting), Just right, High variance (overfitting)
formulas: $x_1$, $x_2$
diagrams: Three 2D scatter plots with decision boundaries of increasing complexity.
  Left: linear boundary (underfitting). Center: smooth curve (good fit). Right: jagged boundary (overfitting).
```

### Pass 2: Transcript Fusion

Text-only call. Receives structured slide extractions + aligned transcript segments.

**Prompt:**
```
System prompt:
  Generate comprehensive lecture notes by combining the transcript with extracted
  slide content. Rules:
  
  1. The transcript is the primary narrative — use it to explain concepts in the
     speaker's own words and ordering.
  2. Embed formulas from the slide extractions EXACTLY as provided (do not modify LaTeX).
  3. Use diagram descriptions to add context where the speaker references visuals.
  4. Insert slide images at their correct positions: ![Slide N](filename.png)
  5. Output: markdown with LaTeX math.

Content:
  === Slide 3 (1:49 - 6:49) [slide_003_109.00s.png] ===
  Extracted:
    title: Bias and Variance
    formulas: $x_1$, $x_2$
    diagrams: Three 2D scatter plots with decision boundaries...
  
  Transcript [1:49 - 6:49]:
  "Let me now show you what bias and variance looks like. On the left..."
```

### Characteristics

- **Cost:** Two LLM calls. Pass 1: vision tokens (~similar to current). Pass 2: ~15-20K text tokens.
- **Speed:** ~1.3-1.5x current. Pass 1 ≈ current time. Pass 2 is text-only (fast, ~5-10s).
- **Math quality:** High — Pass 1 extracts LaTeX faithfully; Pass 2 preserves it verbatim.
- **Best for:** Math/science lectures, content where formula precision matters.

## Experiment Structure

```
/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/
  budget_gen.py      # Approach 1: transcript + OCR → notes
  premium_gen.py     # Approach 2: vision extraction + transcript fusion → notes
  common.py          # Shared utilities:
                     #   - load_job_data(job_dir) → transcript, slides, timestamps
                     #   - align_transcript_to_slides(transcript, slide_timestamps)
                     #   - run_ocr(slide_path) → text
                     #   - dispatch_llm(prompt, images, backend) → streamed text
                     #   - find_backend() (reuse from engine/notes_generator.py)
  run_both.py        # CLI: run both approaches on a job dir, save outputs
```

### Usage

```bash
# Run budget approach on a job
python budget_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/<job-id>/

# Run premium approach
python premium_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/<job-id>/

# Run both for comparison
python run_both.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/<job-id>/
```

### Backend Selection

Same env vars as current app:
- `PREFERRED_AI_BACKEND=auto|claude-cli|codex-cli|anthropic|openai|openrouter`
- `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`
- `CLAUDE_CLI_PATH`, `CODEX_CLI_PATH`

## Test Cases

| Job ID | Language | Slides | Duration | Transcript | Content |
|--------|----------|--------|----------|------------|---------|
| `35bcb105-...` | English | 6 | 526s | mlx-whisper, 131 segs | Deep learning bias/variance |
| `b612517b-...` | Chinese | 5 | 404s | yt-dlp subs, 138 segs | RL Bellman equation (math-heavy) |

## Success Criteria

1. Budget approach produces notes primarily from transcript content with slides as illustrations.
2. Premium approach produces notes with correct LaTeX formulas extracted from slides.
3. Both embed slide images at correct positions matching the lecture flow.
4. Neither approach takes more than ~1.5x the time of the current single-pass approach.
5. Both support CLI agents and API backends.
