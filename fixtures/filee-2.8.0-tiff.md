Three synthetic source images converted offline by official Filee v2.8.0 Linux x64 portable CLI.
Release: https://github.com/KnifeLemon/Filee/releases/tag/v2.8.0
Release archive SHA-256: 9dd25a7445410beafb3291fba0f78d6dbe6a2928bb8ad8e5896aef557c83861c; maintainer ECDSA P-256 signed checksum also verified. No network during conversion (socket access denied), no account. No third-party media/source code/executable bundled.
Command: filee-cli convert <synthetic PNG> --to tiff --output <directory> --json

| Fixture | Source | Actual bytes | SHA-256 | Decoded sample SHA-256 |
|---|---|---:|---|---|
| filee-2.8.0-alpha.tiff | 32×4 RGBA, RGB(173,37,219), alpha 0,1,63,127,128,191,254,255 in four-pixel columns | 380 | 54c3d30a095f53a9f3d5be8d4f262f79852802c381a1a9a8542848c5e4db9fb1 | 73513e52e1bb901d44c4d5f6a091ef2b3825ae27332e96e016382e5b170e7e21 |
| filee-2.8.0-random.tiff | 96×90 synthetic random RGBA, full 12-bit LZW dictionary growth and reset | 47608 | 552c9bd33b4d8e62cf05a1af4ce7d16d1802d493fd1255e81661bcaa5808718e | 3aab38934635b1eb3e5fd0a97c7701d855c8b8151c2d2c7ac312dc955beb0f73 |
| filee-2.8.0-rgb.tiff | 9×5 RGB; pixel i = (17i,41i,109i) mod 256 | 326 | 198a8dd992df764aab3d56ae4c0750c65a7ceb6cc343ac9ba11de6dda439f44a | 4917a42d164e1ac34bf0dbb5d9223709dc11a3d6fea41f891278ffdad2f5d2b3 |

All use Classic TIFF LZW compression (5), horizontal prediction (2), strip storage, 8-bit samples, top-left orientation, known standard primaries/white point. Alpha is unassociated. The decoded bytes were independently verified against the synthetic inputs with Pillow and the bounded prototype. These data are regression fixtures, not Filee software.
