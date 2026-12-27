"""Narrow, standard-library RGB/RGBA8 decoder for bounded self-generated QA fixtures only."""
import struct,zlib

def read_png(blob):
    # Independent small PNG decoder for the browser's 8-bit RGB/RGBA exports,
    # covering every scanline filter and checking CRC, dimensions and final length.
    assert blob.startswith(b'\x89PNG\r\n\x1a\n')
    p=8;compressed=[];wh=None
    while p<len(blob):
        n=struct.unpack_from('>I',blob,p)[0]
        kind=blob[p+4:p+8];data=blob[p+8:p+8+n]
        assert zlib.crc32(kind+data)&0xffffffff==struct.unpack_from('>I',blob,p+8+n)[0]
        p+=n+12
        if kind==b'IHDR':
            w,h,depth,color,compression,filt,interlace=struct.unpack('>IIBBBBB',data)
            assert depth==8 and color in [2,6] and compression==filt==interlace==0
            wh=w,h;color_channels=3 if color==2 else 4
        if kind==b'IDAT': compressed.append(data)
        if kind==b'IEND':break
    assert p==len(blob) and wh
    w,h=wh;bpp=color_channels;stride=w*bpp
    # This verifier only accepts our individual 8×6 PNG products; bound output
    # before inflate so a changed evidence ZIP cannot consume arbitrary memory.
    assert (w,h)==(8,6)
    limit=h*(stride+1)
    decoder=zlib.decompressobj();raw=decoder.decompress(b''.join(compressed),limit+1)
    assert decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail and len(raw)==limit
    rows=[];prev=bytearray(stride)
    def paeth(a,b,c):
        prediction=a+b-c
        pa,pb,pc=abs(prediction-a),abs(prediction-b),abs(prediction-c)
        return a if pa<=pb and pa<=pc else b if pb<=pc else c
    for y in range(h):
        i=y*(stride+1);f=raw[i];cur=bytearray(raw[i+1:i+1+stride]);assert f in range(5)
        for x in range(stride):
            a=cur[x-bpp] if x>=bpp else 0;b=prev[x];c=prev[x-bpp] if x>=bpp else 0
            q=[0,a,b,(a+b)//2,paeth(a,b,c)][f]
            cur[x]=(cur[x]+q)&255
        rows.append([tuple(cur[x:x+bpp]) if bpp==4 else tuple(cur[x:x+bpp])+(255,) for x in range(0,stride,bpp)])
        prev=cur
    return rows

