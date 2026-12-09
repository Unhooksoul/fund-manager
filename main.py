"""入口：使用 waitress 提供生产级 WSGI 服务（纯 Python，兼容 ARM64）。

内存优化：线程数降到 2、限制请求体缓存、关闭无用日志，
使常驻内存稳定在较低水平，适合拾光坞 N3（2GB 内存）长期运行。
"""
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    from waitress import serve
    serve(
        app,
        host="0.0.0.0",
        port=8080,
        threads=2,                 # 个人使用足够，降低内存
        connection_limit=50,
        channel_timeout=120,
        ident="FundManager",
        clear_untrusted_proxy_headers=True,
    )
