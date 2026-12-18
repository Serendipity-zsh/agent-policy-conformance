# Agent Policy Conformance

**用于验证 MCP 工具边界授权行为的本地一致性测试工具。**

Agent Policy Conformance（APC）通过 stdio 启动 MCP Server，并对它运行同一组 JSON 场景，检查工具调用是否被允许、拒绝或要求审批。如果服务端提供只读审计或状态查询工具，APC 还可以检查调用前后的状态变化。

APC 不实现授权策略，也不代理工具流量。它帮助团队比较现有策略引擎、网关和 MCP Server 的实际行为。

## 快速开始

需要 Python 3.10 或更高版本。

~~~sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
apc demo
~~~

Demo 会启动一个本地内存 MCP Server，并运行三个无害场景：小额退款被允许、中额退款要求审批、大额退款被拒绝。状态只写入本地计数器，不会访问外部服务。

## 运行测试套件

~~~sh
apc run examples/refund-policy.json --report conformance-report.json
~~~

套件会直接启动配置中的子进程，不经过 Shell。当前版本支持 MCP stdio transport。

## 安全边界

- 只对自己控制的本地 fixture 或临时测试环境运行场景。工具调用可能有真实副作用。
- 不要连接生产系统，也不要提供生产凭据。
- 报告不包含工具参数和环境变量；但目标程序仍以运行 APC 的用户权限执行。
- 状态探针的可信度取决于目标服务端提供的只读查询工具。APC 无法独立证明服务端没有执行外部副作用。
- APC 不认证一个系统“绝对安全”。

详细格式和限制见 [英文 README](README.md) 与 [suite format](docs/suite-format.md)。

## 许可证

MIT，见 [LICENSE](LICENSE)。
