## This file is for overriding specific declarations from DDLC
## Use this if you want to change a few variables, but don't want
## to replace entire script files that are otherwise fine.

## Normal overrides
## These overrides happen after any of the normal init blocks in scripts.
## Use these to change variables on screens, effects, and the like.
init 10 python:
    pass

## GUI sizes
## The end of gui.rpy of the original game changes the sizes of the text, the textbox and the
## menus when the device is "touch" or "small", which is every phone, and MAS is drawn for the
## sizes of the PC. Those two variants are taken off while that block runs (gui.rpy runs at -2)
## and put back right after, so nothing else changes. On a PC there is nothing to take off.
init -3 python:
    _mas_gui_variants = config.variants
    config.variants = [v for v in config.variants if v not in ("touch", "small")]

init -1 python:
    config.variants = _mas_gui_variants

## Early overrides
## These overrides happen before the normal init blocks in scripts.
## Use this in the rare event that you need to overwrite some variable
## before it's called in another init block.
## You likely won't use this.
init -10 python:
    pass

## Super early overrides
## You'll need a block like this for creator defined screen language
## Don't use this unless you know you need it
python early:
    pass
