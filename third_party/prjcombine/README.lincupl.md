# Project Combine XC9500XL database in lincupl

`tools/xc95_tables.py` generates the XC9500XL device tables
`src/xc95fit/xc95_tables.c` from `xc9500xl.txt` in this directory. The
tables give the fuse layout, the routing choices of the function block
inputs and the pins of every package; the JEDEC decoder of the simulator
(`src/sim/jed95.c`) and later the XC9500XL fitter use them. Nothing reads
this directory at run time.

The pin maps of the XC9500XL catalog entries (`devices/fitters/xc9536xl.dev`,
`xc9572xl.dev`, `xc95144xl.dev`, `xc95288xl.dev`) follow the package
bonding in the same database.

## Origin

`xc9500xl.txt` is the text form of the XC9500XL database of Project
Combine:

- https://codeberg.org/prjunnamed/prjcombine, commit
  `57daaa0e381de7b306f54be8458adb44eab7394b`, file `databases/xc9500xl.txt`
  (SHA-256 `796e03f63825150ec965c5497abb72bd01dc671773964ab22c26f9ba2c90925d`).

The file is unchanged.

## Licence

Project Combine is available under the 0BSD license or the Apache License
2.0; lincupl uses it under 0BSD (`LICENSE-0BSD.txt`, the licence text of
the repository at that commit). The generated tables carry the same notice
in their header.

## Regenerating

    python3 tools/xc95_tables.py third_party/prjcombine/xc9500xl.txt \
        -o src/xc95fit/xc95_tables.c

The generator rejects database items it does not know. The 5 V XC9500 and
the XC9500XV databases (`xc9500.txt`, `xc9500xv.txt`) have the same form
and would be added as further tables.
