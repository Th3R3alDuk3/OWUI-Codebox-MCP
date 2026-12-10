# Images

## Removing the background

rembg cuts out an image's main subject offline with the isnet-general-use
model. Always pass its session: rembg's default model is not installed.

```python
from PIL import Image
from rembg import new_session, remove

session = new_session("isnet-general-use")

cutout = remove(Image.open("photo.jpg"), session=session)
cutout.save("cutout.png")
```

The cutout is RGBA with a transparent background, so save it as PNG or WebP.
`bgcolor=(255, 255, 255, 255)` fills the background instead, `only_mask=True`
returns the mask alone and `post_process_mask=True` gives hard edges, as
products and logos need. To put the subject on another picture, resize that
to the cutout's size and use
`Image.alpha_composite(background.convert("RGBA"), cutout)`. An image takes
about 2 s on 2 vCPUs. Where fur or a subject without contrast fills the frame,
parts of it can come out semi-transparent.
