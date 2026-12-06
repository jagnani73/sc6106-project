// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts@5.6.1/token/ERC20/ERC20.sol";

/// @title TestSGD
/// @notice Test stablecoin for the invoice financing demo. It has no value.
/// @dev Any address can mint a fixed amount from the faucet once per cooldown period.
contract TestSGD is ERC20 {
    uint256 public constant FAUCET_AMOUNT = 100_000 ether;
    uint256 public constant FAUCET_COOLDOWN = 1 days;

    mapping(address => uint256) public lastFaucetAt;

    event FaucetUsed(address indexed account, uint256 amount);

    error FaucetCooldown(uint256 availableAt);

    constructor() ERC20("Test Singapore Dollar", "tSGD") {}

    /// @notice Mints FAUCET_AMOUNT tSGD to the caller.
    function faucet() external {
        uint256 last = lastFaucetAt[msg.sender];
        if (last != 0 && block.timestamp < last + FAUCET_COOLDOWN) {
            revert FaucetCooldown(last + FAUCET_COOLDOWN);
        }
        lastFaucetAt[msg.sender] = block.timestamp;
        _mint(msg.sender, FAUCET_AMOUNT);
        emit FaucetUsed(msg.sender, FAUCET_AMOUNT);
    }
}
