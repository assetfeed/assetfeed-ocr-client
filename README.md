# AssetFeed OCR API client: image to text for Python and JavaScript

Python and JavaScript client for the [AssetFeed OCR API](https://assetfeed.com/models/ocr?utm_source=assetfeed-ocr-client&utm_medium=readme). Image to text for photos,
screenshots and scans, including Cyrillic, Arabic, Chinese, Japanese, Korean and other non-Latin scripts.
A pytesseract and tesseract.js alternative with no runtime dependencies.

Scripts: Latin, Cyrillic, Arabic, Hebrew, Devanagari, Bengali, Gujarati, Ethiopic, Korean, Chinese and Japanese.

## Install

```sh
pip install assetfeed-ocr
npm install assetfeed-ocr
```

Python 3.9 or later. Node.js 18 or later.

## API key

Sign in at [assetfeed.com](https://assetfeed.com?utm_source=assetfeed-ocr-client&utm_medium=readme), create a key on the [API keys page](https://assetfeed.com/api-keys?utm_source=assetfeed-ocr-client&utm_medium=readme)
and put it in the `ASSETFEED_API_KEY` environment variable, or pass it to the client. Calls use credits,
see [pricing](https://assetfeed.com/pricing?utm_source=assetfeed-ocr-client&utm_medium=readme).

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

The API detects the script itself, so there is no language setting. `lang`, `config` and the tesseract.js language argument are accepted and ignored.

## Limits

- PNG, JPEG, WebP or GIF. Other formats raise an error before anything is uploaded.
- A file or bytes: up to 3 MB per image (the request body is capped at 4 MB). For larger images, pass a URL: up to 15 MB.
- The API accepts up to 8 images per request and joins their text into one string. This client sends one image per
  request, so each image's text stays separate.

## Errors

Every failure raises `AssetFeedOCRError` with `status` (the HTTP status) and `code` (the API error code), for example
`401 invalid_api_key` or `429 insufficient_credits`. On a 429 rate limit with a short `Retry-After`, the client waits and retries once.
`insufficient_credits` is not retried.

## Data

How we handle the images you send: [inference data policy](https://assetfeed.com/inference-data-policy?utm_source=assetfeed-ocr-client&utm_medium=readme).

## Development

```sh
make test
```

Runs the Python tests and the npm tests against a local mock server. With `ASSETFEED_API_KEY` set, one live test
per package also calls the API.

## License

MIT
