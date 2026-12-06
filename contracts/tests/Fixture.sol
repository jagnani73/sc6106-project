// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TestSGD} from "contracts/TestSGD.sol";
import {InvoiceRegistry} from "contracts/InvoiceRegistry.sol";
import {InvoiceMarket} from "contracts/InvoiceMarket.sol";
import {Actor} from "contracts/tests/Actor.sol";

/// @notice Shared setup for the registry and market suites. All members are internal, because Remix runs
///         every public function without parameters as a test.
abstract contract Fixture {
    TestSGD internal token;
    InvoiceRegistry internal registry;
    InvoiceMarket internal market;

    Actor internal supplier;
    Actor internal buyer;
    Actor internal financier;
    Actor internal outsider; // never verified

    address internal constant TREASURY = address(0xFEE);
    uint16 internal constant FEE_BPS = 50; // 0.5%
    uint256 internal constant FACE = 10_000 ether;
    uint256 internal constant ASK = 9_700 ether; // 3% discount

    bytes32 internal constant SUPPLIER_UEN = keccak256("201912345A");
    bytes32 internal constant BUYER_UEN = keccak256("198700001K");
    bytes32 internal constant FINANCIER_UEN = keccak256("200500077M");

    function _deploy() internal {
        token = new TestSGD();
        registry = new InvoiceRegistry();
        market = new InvoiceMarket(registry, token, TREASURY, FEE_BPS, 0);
        registry.grantRole(registry.MARKET_ROLE(), address(market));

        supplier = new Actor(registry, market, token);
        buyer = new Actor(registry, market, token);
        financier = new Actor(registry, market, token);
        outsider = new Actor(registry, market, token);

        registry.registerCompany(address(supplier), SUPPLIER_UEN, "Acme Components Pte Ltd");
        registry.registerCompany(address(buyer), BUYER_UEN, "Global Retail Pte Ltd");
        registry.registerCompany(address(financier), FINANCIER_UEN, "Lion City Capital Pte Ltd");
    }

    function _numberHash(string memory invoiceNumber) internal pure returns (bytes32) {
        return keccak256(bytes(invoiceNumber));
    }

    function _newInvoice(string memory invoiceNumber, string memory document) internal returns (uint256) {
        return supplier.createInvoice(
            address(buyer), _numberHash(invoiceNumber), FACE, uint64(block.timestamp + 30 days), keccak256(bytes(document))
        );
    }

    function _key(string memory invoiceNumber) internal view returns (bytes32) {
        return registry.invoiceKeyOf(SUPPLIER_UEN, BUYER_UEN, _numberHash(invoiceNumber));
    }

    /// @dev The 4-byte selector of a revert, widened for Assert.equal.
    function _sel(bytes memory revertData) internal pure returns (bytes32) {
        return bytes32(bytes4(revertData));
    }

    function _status(uint256 tokenId) internal view returns (uint256) {
        return uint256(registry.statusOf(tokenId));
    }
}
