#!/usr/bin/env python3
"""Blood Anything CLI entry point and compatibility facade.

Implementation lives in the blood_anything_lib package; public names remain
importable from this module for tests and installed scripts.
"""
import sys
import types

import blood_anything_lib as _lib
from blood_anything_lib import *  # noqa: F401,F403
from blood_anything_lib import __all__ as _all_names

__all__ = list(_all_names)


class _CompatModule(types.ModuleType):
    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        _lib._propagate_setattr(name, value)


sys.modules[__name__].__class__ = _CompatModule

if __name__ == "__main__":
    sys.exit(main())
