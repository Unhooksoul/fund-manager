"""入口：使用 waitress 提供生产级 WSGI 服务（纯 Python，兼容 ARM64）。"""
from app import create_app

app = create_app()

if __name__ == "__main__":
    from waitress import serve
    serve(app, host="0.0.0.0", port=8080, threads=4, ident="FundManager")
