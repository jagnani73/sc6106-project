// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TestSGD} from "contracts/TestSGD.sol";
import {InvoiceRegistry} from "contracts/InvoiceRegistry.sol";
import {InvoiceMarket} from "contracts/InvoiceMarket.sol";

/// @notice One test participant. Remix sends every test call from the test contract, so each role
///         (supplier, buyer, financier, outsider) needs its own contract address to act as msg.sender.
contract Actor {
    InvoiceRegistry private immutable registry;
    InvoiceMarket private immutable market;
    TestSGD private immutable token;

    constructor(InvoiceRegistry registry_, InvoiceMarket market_, TestSGD token_) {
        registry = registry_;
        market = market_;
        token = token_;
    }

    function faucet() external {
        token.faucet();
    }

    function approveMarket(uint256 amount) external {
        token.approve(address(market), amount);
    }

    function registerCompany(address wallet, bytes32 uenHash, string calldata name, bool financier) external {
        registry.registerCompany(wallet, uenHash, name, financier);
    }

    function createInvoice(address buyer, bytes32 numberHash, uint256 faceValue, uint64 dueDate, bytes32 docHash)
        external
        returns (uint256)
    {
        return registry.createInvoice(buyer, numberHash, faceValue, dueDate, docHash);
    }

    function confirm(uint256 tokenId) external {
        registry.confirmInvoice(tokenId);
    }

    function reject(uint256 tokenId) external {
        registry.rejectInvoice(tokenId);
    }

    function cancel(uint256 tokenId) external {
        registry.cancelInvoice(tokenId);
    }

    function transferInvoice(address to, uint256 tokenId) external {
        registry.transferFrom(address(this), to, tokenId);
    }

    function callMarkListed(uint256 tokenId) external {
        registry.markListed(tokenId);
    }

    function list(uint256 tokenId, uint256 askPrice) external {
        market.listInvoice(tokenId, askPrice);
    }

    function delist(uint256 tokenId) external {
        market.delistInvoice(tokenId);
    }

    function fund(uint256 tokenId, uint256 maxPrice) external {
        market.fundInvoice(tokenId, maxPrice);
    }

    function repay(uint256 tokenId) external {
        market.repayInvoice(tokenId);
    }

    function markDefault(uint256 tokenId) external {
        market.markDefault(tokenId);
    }

    function setFinancierOf(address wallet, bool financier) external {
        registry.setFinancier(wallet, financier);
    }

    function setFee(uint16 feeBps, address treasury) external {
        market.setFee(feeBps, treasury);
    }
}
