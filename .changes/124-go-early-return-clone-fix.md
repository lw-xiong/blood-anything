### fix: clone owned strings on split and reassignment
- Clone string receivers for `strings.Split` and clone assigned string names so borrowed Go strings remain usable.

