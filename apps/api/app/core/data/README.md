# Bundled data

- `common_passwords.txt.gz`: 56,138 common passwords (case-folded, de-duplicated, gzip), used to reject weak passwords (docs/security.md §2). It combines two SecLists files (https://github.com/danielmiessler/SecLists, `Passwords/Common-Credentials/`):
  - `10k-most-common.txt`: all entries. Upstream SHA-256 `68782d6a4a19a4768d5f15dd66bd534e7a33055cc755411e33f16d18c50fdcce`.
  - `xato-net-10-million-passwords-1000000.txt`: entries of 12–128 printable ASCII characters, the only ones the 12-character minimum leaves relevant. Upstream SHA-256 `424a3e03a17df0a2bc2b3ca749d81b04e79d59cb7aeec8876a5a3f308d0caf51`.

  Built with: concatenate, keep printable ASCII, drop blank lines, case-fold, keep the first occurrence, `gzip -9 -n`. SHA-256 of the result: `0daf2291af98719049d9135f82a35fe8f4ac34394c7cf962d7847cc640ba911a`.

## Licence (SecLists)

MIT License

Copyright (c) 2018 Daniel Miessler

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
