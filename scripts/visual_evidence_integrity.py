"""Shared structural integrity for original browser reports, manifests and PNGs.
This verifies files, not authenticity of the recorded browser interaction.
"""
import hashlib
import json
import math
from pathlib import Path
import struct
import zlib

JSON_LIMIT=10*1024*1024
PNG_LIMIT=20*1024*1024
MANIFEST='manifest.json'


def require(condition,message):
    if not condition:raise ValueError(message)


def evidence_root(root):
    root=Path(root)
    require(root.is_dir() and not root.is_symlink(),'Unsafe evidence directory')
    return root


def read_file(path,limit):
    path=Path(path)
    require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=limit,
            f'Unsafe or missing evidence: {path.name}')
    with path.open('rb') as stream:data=stream.read(limit+1)
    require(0<len(data)<=limit,f'Invalid evidence size: {path.name}')
    return data


def parse_json(data):
    def pairs(values):
        out={}
        for key,value in values:
            require(key not in out,'Duplicate JSON evidence property')
            out[key]=value
        return out
    def constant(_):raise ValueError('Non-finite evidence number')
    def finite(raw):
        number=float(raw)
        require(math.isfinite(number),'Non-finite evidence number')
        return number
    return json.loads(data.decode('utf-8'),object_pairs_hook=pairs,parse_constant=constant,parse_float=finite)


def read_json(path):
    return parse_json(read_file(path,JSON_LIMIT))


def digest_file(path):
    return hashlib.sha256(read_file(path,PNG_LIMIT)).hexdigest()


def png_dimensions(path):
    """Validate every PNG chunk's bounds and CRC, then exact terminal IEND."""
    data=read_file(path,PNG_LIMIT)
    require(data.startswith(b'\x89PNG\r\n\x1a\n'),'Invalid PNG signature')
    offset=8;dims=None;has_data=False;seen_idat=False;data_closed=False
    while offset+12<=len(data):
        length=struct.unpack_from('>I',data,offset)[0]
        end=offset+length+12
        require(end<=len(data),'Truncated PNG chunk')
        kind=data[offset+4:offset+8];payload=data[offset+8:end-4]
        require(all(65<=c<=90 or 97<=c<=122 for c in kind) and 65<=kind[2]<=90,'Invalid PNG chunk type')
        require(zlib.crc32(kind+payload)&0xffffffff==struct.unpack_from('>I',data,end-4)[0],'Invalid PNG CRC')
        if kind==b'IHDR':
            require(offset==8 and length==13,'Invalid PNG header')
            dims=struct.unpack_from('>II',payload)
            require(all(0<n<16000 for n in dims),'Invalid PNG dimensions')
            depth,color,compression,filter_method,interlace=payload[8:]
            require(depth in {0:(1,2,4,8,16),2:(8,16),3:(1,2,4,8),4:(8,16),6:(8,16)}.get(color,())
                    and compression==filter_method==0 and interlace in (0,1),'Invalid PNG image parameters')
        else:
            require(dims is not None,'PNG header must be first')
            if kind==b'IDAT':
                require(not data_closed,'Non-consecutive PNG image data')
                seen_idat=True
                has_data=has_data or bool(payload)
            elif kind==b'IEND':
                require(length==0 and end==len(data) and has_data,'Incomplete PNG or trailing bytes')
                return dims
            elif seen_idat:data_closed=True
        offset=end
    raise ValueError('Missing PNG end')


def verify_manifest(root,actual,create=False,message='Raw evidence changed'):
    """Create an initial manifest exclusively, never replace an existing one."""
    manifest=evidence_root(root)/MANIFEST
    if create:
        try:
            # x also refuses an existing dangling symlink; no check-then-write
            # which could silently recreate or repair a prior receipt.
            with manifest.open('x',encoding='utf-8') as stream:
                json.dump(actual,stream,sort_keys=True)
        except FileExistsError:pass
    data=read_file(manifest,JSON_LIMIT)
    require(parse_json(data)==actual,message)
    # Hash the exact bytes that were parsed and matched, not a second read.
    return hashlib.sha256(data).hexdigest()
