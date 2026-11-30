# AssetFeed OCR client

Read text from photos, screenshots and scans with the [AssetFeed OCR API](https://assetfeed.com/models/ocr).
One Python package and one npm package, no runtime dependencies.

Scripts: Latin, Cyrillic, Arabic, Hebrew, Devanagari, Bengali, Gujarati, Ethiopic, Korean, Chinese and Japanese.

## Install

```sh
pip install assetfeed-ocr
npm install assetfeed-ocr
```

Python 3.9 or later. Node.js 18 or later.

## API key

Sign in at [assetfeed.com](https://assetfeed.com), create a key on the [API keys page](https://assetfeed.com/api-keys)
and put it in the `ASSETFEED_API_KEY` environment variable, or pass it to the client. Calls are paid in credits,
see [pricing](https://assetfeed.com/pricing).

## Python

```python
from assetfeed_ocr import image_to_string, read

text = image_to_string("receipt.jpg")
texts = read(["page-1.png", "page-2.png"])  # one string per image, in order
```

An image can be a file path, bytes, an open file, an http(s) URL or a Pillow image.
To pass the key in code: `Client(api_key="...").image_to_string(image)`.

## JavaScript

```js
import { recognize, read } from "assetfeed-ocr";

const { data: { text } } = await recognize("receipt.jpg");
const texts = await read(["page-1.png", "page-2.png"]); // one string per image, in order
```

An image can be a file path, a Buffer or Uint8Array, a Blob or an http(s) URL.
To pass the key in code: `new Client({ apiKey: "..." }).recognize(image)`. CommonJS `require` works too.

## Replace pytesseract or tesseract.js

```diff
- import pytesseract
+ import assetfeed_ocr as pytesseract

  text = pytesseract.image_to_string(Image.open("scan.png"), lang="eng")
```

```diff
- import Tesseract from "tesseract.js";
+ import * as Tesseract from "assetfeed-ocr";

  const { data: { text } } = await Tesseract.recognize("scan.png", "eng");
```

There is no language setting. `lang`, `config` and the tesseract.js language argument are accepted and ignored.

## Limits

- PNG, JPEG, WebP or GIF. Other formats are refused before anything is sent.
- Up to 15 MB per image given as a URL.
- An image sent from a file or from memory has to fit in a 4 MB request, which is about 3 MB of image data.
  For larger images pass a URL.
- The API takes up to 8 images in one request and returns their text as one string, so this client sends
  one image per request to keep each image's text separate.

## Errors

Every failure raises `AssetFeedOCRError` with `status` (the HTTP status) and `code` (the API error code), for example
`401 invalid_api_key` or `429 insufficient_credits`. When the API answers 429 with a short `Retry-After`, the client
waits and tries once more.

## Data

How we handle the images you send: [inference data policy](https://assetfeed.com/inference-data-policy).

## Development

```sh
make test
```

Runs the Python tests and the npm tests against a local mock server. With `ASSETFEED_API_KEY` set, one live test
per package also calls the API.

## License

MIT
