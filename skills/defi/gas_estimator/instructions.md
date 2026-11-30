# Gas estimator

Call `estimate` after checking RPC health and before preparing a transaction.
Choose the chain and operation. Use the medium tier unless the operator requests
a different priority. The default quote uses a fixed gas budget for the operation.

For a native transfer simulation, supply the recipient and the actual amount in
base units. For an ERC-20 simulation, also provide the sender and token.
Use an address book contact or a public address. Pass a configured token symbol
or contract address for ERC-20. Resolve an ambiguous contact with the operator.

Report the chain, tier, gas source, and execution fee budget. The eventual fee
depends on inclusion price and gas consumed. On rollups, additional L1 data
fees may apply. Include a USD estimate only when the host supplies an ETH price.
