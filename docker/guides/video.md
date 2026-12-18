# Explainer videos

Explainer videos are built from code, not a video model: animated HTML
scenes with narration from `say` in /opt/guides/audio.md. Everything below
runs offline. Cells run in Jupyter, so use `await` at the top level and the
async Playwright API.

1. Split the script into scenes and synthesize each scene's narration first;
   its duration sets the scene's length.
2. Write each scene as one self-contained HTML page at 1920×1080: inline CSS,
   SVG and JS only, nothing loaded from a URL. Animate with CSS animations or
   the Web Animations API, timed from the scene's start; transitions and
   timers do not advance. For canvas or scripted drawing, define
   `window.draw(t)` (t in ms) and call it per frame instead. Fonts: DejaVu,
   Liberation, Carlito, Caladea, Noto CJK and Noto Color Emoji. For formulas,
   save a matplotlib mathtext figure as SVG and inline it.
3. Render frame by frame, seeking every animation, so timing is exact however
   slow the render is:

```python
from subprocess import PIPE, Popen

from playwright.async_api import async_playwright


async def render(html, seconds, path, fps=30, width=1920, height=1080):
    ffmpeg = Popen([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe",
        "-framerate", str(fps), "-i", "-", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", path,
    ], stdin=PIPE)
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path="/usr/bin/chromium-headless-shell")
        page = await browser.new_page(
            viewport={"width": width, "height": height})
        await page.set_content(html)
        await page.evaluate("document.fonts.ready")
        for frame in range(round(seconds * fps)):
            await page.evaluate(
                "t => document.getAnimations().forEach("
                "a => { a.pause(); a.currentTime = t; })",
                frame * 1000 / fps)
            ffmpeg.stdin.write(await page.screenshot(type="jpeg", quality=90))
        await browser.close()
    ffmpeg.stdin.close()
    ffmpeg.wait()


seconds = say(narration, "scene1.wav")
await render(html, seconds + 0.5, "scene1.mp4")
```

4. Add the narration, padded with silence to the scene's length:
   `ffmpeg -i scene1.mp4 -i scene1.wav -c:v copy -af apad -c:a aac -b:a 160k -shortest scene1_av.mp4`.
5. Join the scenes: list them as `file 'scene1_av.mp4'` lines in
   `scenes.txt`, then `ffmpeg -f concat -i scenes.txt -c copy video.mp4`.
   For captions, show the text in the HTML or burn in an SRT file with
   `-vf subtitles=captions.srt`.

Rendering manages about 20 frames per second at 1920×1080 on 2 vCPUs, so
render one or a few scenes per call to stay within the call's time limit.
