Self-generated, 1-second, 96×64, 8 fps silent MPEG-4/H.264 solid-color test clips. No third-party content or audio. Each 1796 bytes.
Commands (replace color with red/green/blue): ffmpeg -nostdin -v error -f lavfi -i color=c=red:s=96x64:r=8 -t 1 -c:v libx264 -pix_fmt yuv420p media-queue-A.mp4
A/red SHA256 154bca31b0f6738333cb34ec75e7ebbbe096bb7eed43b0bafd8f4e4f890ff752
B/green SHA256 eb1968d6e3d663698b7075e8dfd4f14fc4a2ceeae2db0aa617d792511561f315
C/blue SHA256 e3d5ccb5bd21eee149a869a0b05daf7ea19f7b65b6d85ba709a1c9af8c258530
