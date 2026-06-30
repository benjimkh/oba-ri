C# service extraction helpers mine backend repositories for high-signal
organizational facts:

- database bindings from `appsettings*.json`
- REST route surfaces from controller attributes
- enum contracts from source declarations
- gRPC dependencies from `using Neptune.Grpc...` and client registrations

The goal is not full source understanding. It is to convert stable, structured
signals from production code into candidate KOs with explicit provenance.

