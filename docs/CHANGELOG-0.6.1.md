# olcaBASIC 0.6.1

Released 09/12/2026.

## A system that uses another of your 00: folders calculates

Since 0.5.2 a process in any folder starting `00:` is your own and links
directly, without a bridge. `MAKE PROCESS` followed that, but the bridge
check at `CALCULATE` (rule BR-03) still read a process in another 00:
folder as background, so the process was made and the system then
refused to calculate. Both now agree: a provider in any 00: folder links
directly.

## A NOTE when a process uses one from another 00: folder

When an `INPUT` or `OUTPUT` links to a process in a different 00: folder
from the ones the program builds in, a NOTE names that folder:

```
  NOTE: 'electricity_switch' is in '00: Training/composite example/electricity',
  another of your 00: folders, so it is used directly (no bridge). If you
  meant a process of your own in '00: Liam', check the name.
```

It is easy to do by mistake: a name one character away from your own
process can match someone else's model. The NOTE is not given for a
bridge, for a process made in the same session, or for a sub-folder of a
folder the program builds in, and it is given once for each process.

Found on a course program, 09/12/2026.
