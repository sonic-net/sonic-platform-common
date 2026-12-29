from collections import abc
import functools
import os

def read_only_cached_api_return(func):
    """Cache until func() returns a non-None, non-empty collections cache_value."""
    cache_name = f'_{func.__name__}_cache'
    def wrapper(self):
        if not self.cache_enabled:
            return func(self)
        if not hasattr(self, cache_name):
            cache_value = func(self)
            setattr(self, cache_name, cache_value)
        else:
            cache_value = getattr(self, cache_name)
            if cache_value is None or (isinstance(cache_value, abc.Iterable) and not cache_value):
                cache_value = func(self)
                setattr(self, cache_name, cache_value)
        return cache_value
    return wrapper


def read_only_cached_paged_memory_api(flat_default, unresolved_default=None):
    """Cache paged-memory getter results without caching transient flat-memory read failures."""
    def decorator(func):
        @functools.wraps(func)
        def paged_or_flat(self):
            flat = self.is_flat_memory()
            if flat is None:
                return None
            if flat:
                return flat_default
            return func(self)

        cached = read_only_cached_api_return(paged_or_flat)

        @functools.wraps(func)
        def wrapper(self):
            value = cached(self)
            return unresolved_default if value is None else value

        return wrapper
    return decorator
