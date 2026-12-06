// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "remix_tests.sol";
import {IAccessControl} from "@openzeppelin/contracts@5.6.1/access/IAccessControl.sol";
import {InvoiceRegistry} from "contracts/InvoiceRegistry.sol";
import {Fixture} from "contracts/tests/Fixture.sol";

/// @notice Tests run in source order and share state.
contract InvoiceRegistryTest is Fixture {
    uint256 private constant PENDING = uint256(InvoiceRegistry.Status.Pending);
    uint256 private constant CONFIRMED = uint256(InvoiceRegistry.Status.Confirmed);
    uint256 private constant REJECTED = uint256(InvoiceRegistry.Status.Rejected);
    uint256 private constant CANCELLED = uint256(InvoiceRegistry.Status.Cancelled);

    function beforeAll() public {
        _deploy();
    }

    // ---------------------------------------------------------------- companies

    function registersVerifiedCompanies() public {
        Assert.ok(registry.isActiveCompany(address(supplier)), "supplier should be active");
        Assert.ok(registry.isActiveCompany(address(buyer)), "buyer should be active");
        Assert.ok(!registry.isActiveCompany(address(outsider)), "outsider should not be active");
        Assert.equal(registry.walletOfUen(SUPPLIER_UEN), address(supplier), "UEN not linked to wallet");
        Assert.equal(registry.getCompany(address(buyer)).name, "Global Retail Pte Ltd", "wrong company name");
    }

    function rejectsSecondWalletForSameUen() public {
        try registry.registerCompany(address(outsider), SUPPLIER_UEN, "Impostor Pte Ltd", false) {
            Assert.ok(false, "a UEN must map to one wallet");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.AlreadyRegistered.selector), "wrong revert");
        }
    }

    function onlyVerifierCanRegister() public {
        try outsider.registerCompany(address(outsider), keccak256("199900000Z"), "Self Verified Pte Ltd", true) {
            Assert.ok(false, "a non-verifier registered a company");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(IAccessControl.AccessControlUnauthorizedAccount.selector), "wrong revert");
        }
    }

    function unverifiedCompanyCannotCreateInvoice() public {
        try outsider.createInvoice(
            address(buyer), _numberHash("X-1"), FACE, uint64(block.timestamp + 30 days), keccak256("x-doc")
        ) {
            Assert.ok(false, "an unverified company created an invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.NotActiveCompany.selector), "wrong revert");
        }
    }

    function rejectsInvalidInvoiceInput() public {
        try supplier.createInvoice(
            address(supplier), _numberHash("SELF-1"), FACE, uint64(block.timestamp + 30 days), keccak256("self")
        ) {
            Assert.ok(false, "supplier invoiced itself");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidInput.selector), "self-invoice: wrong revert");
        }
        try supplier.createInvoice(address(buyer), _numberHash("PAST-1"), FACE, uint64(block.timestamp), keccak256("past")) {
            Assert.ok(false, "accepted a due date that is not in the future");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidInput.selector), "due date: wrong revert");
        }
        try supplier.createInvoice(address(buyer), _numberHash("ZERO-1"), 0, uint64(block.timestamp + 1 days), keccak256("zero")) {
            Assert.ok(false, "accepted a zero face value");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidInput.selector), "face value: wrong revert");
        }
    }

    // ---------------------------------------------------------------- creation and duplicates

    function createsPendingInvoice() public {
        uint256 id = _newInvoice("INV-001", "doc-001");
        Assert.equal(id, uint256(1), "first token id should be 1");
        Assert.equal(registry.ownerOf(id), address(supplier), "token not minted to supplier");
        Assert.equal(_status(id), PENDING, "new invoice should be Pending");
        Assert.equal(registry.tokenIdOfKey(_key("INV-001")), id, "key not recorded");
        Assert.equal(
            registry.tokenIdOfDocKey(registry.docKeyOf(SUPPLIER_UEN, keccak256("doc-001"))), id, "document key not recorded"
        );
        Assert.equal(registry.getInvoice(id).faceValue, FACE, "wrong face value");
    }

    function blocksDuplicateInvoiceNumber() public {
        try supplier.createInvoice(
            address(buyer), _numberHash("INV-001"), FACE, uint64(block.timestamp + 30 days), keccak256("doc-001-copy")
        ) {
            Assert.ok(false, "the same invoice number was registered twice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.DuplicateInvoice.selector), "wrong revert");
        }
    }

    function blocksDuplicateDocument() public {
        try supplier.createInvoice(
            address(buyer), _numberHash("INV-001-B"), FACE, uint64(block.timestamp + 30 days), keccak256("doc-001")
        ) {
            Assert.ok(false, "the same document was registered twice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.DuplicateDocument.selector), "wrong revert");
        }
    }

    // ---------------------------------------------------------------- buyer and supplier actions

    function onlyBuyerCanConfirm() public {
        try supplier.confirm(1) {
            Assert.ok(false, "supplier confirmed its own invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.NotBuyer.selector), "wrong revert");
        }
        buyer.confirm(1);
        Assert.equal(_status(1), CONFIRMED, "invoice should be Confirmed");
    }

    function cannotConfirmTwice() public {
        try buyer.confirm(1) {
            Assert.ok(false, "confirmed a Confirmed invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidStatus.selector), "wrong revert");
        }
    }

    function rejectionFreesTheKey() public {
        uint256 id = _newInvoice("INV-002", "doc-002");
        buyer.reject(id);
        Assert.equal(_status(id), REJECTED, "invoice should be Rejected");
        Assert.equal(registry.tokenIdOfKey(_key("INV-002")), uint256(0), "key not released");
        uint256 again = _newInvoice("INV-002", "doc-002");
        Assert.equal(registry.tokenIdOfKey(_key("INV-002")), again, "corrected invoice not registered");
    }

    function cancellationFreesTheKey() public {
        uint256 id = registry.tokenIdOfKey(_key("INV-002"));
        try buyer.cancel(id) {
            Assert.ok(false, "buyer cancelled a supplier invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.NotSupplier.selector), "wrong revert");
        }
        supplier.cancel(id);
        Assert.equal(_status(id), CANCELLED, "invoice should be Cancelled");
        Assert.equal(
            registry.tokenIdOfDocKey(registry.docKeyOf(SUPPLIER_UEN, keccak256("doc-002"))), uint256(0),
            "document key not released"
        );
    }

    // ---------------------------------------------------------------- transfer and role guards

    function blocksDirectTransfers() public {
        try supplier.transferInvoice(address(financier), 1) {
            Assert.ok(false, "token moved outside the market");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.TransfersRestricted.selector), "wrong revert");
        }
        Assert.equal(registry.ownerOf(1), address(supplier), "owner changed");
    }

    function marketHooksOnlyAcceptTheMarket() public {
        try outsider.callMarkListed(1) {
            Assert.ok(false, "a non-market account changed invoice status");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.NotMarket.selector), "wrong revert");
        }
    }

    function marketCanBeSetOnlyOnce() public {
        Assert.equal(registry.market(), address(market), "market not linked");
        // The test contract is the registry admin, yet it cannot repoint the market to itself.
        try registry.setMarket(address(this)) {
            Assert.ok(false, "the admin replaced the market");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.MarketAlreadySet.selector), "wrong revert");
        }
    }

    function adminCannotCallMarketHooks() public {
        try registry.markListed(1) {
            Assert.ok(false, "the admin changed financing status directly");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.NotMarket.selector), "wrong revert");
        }
    }

    function suspendedCompanyCannotCreate() public {
        registry.setCompanyActive(address(supplier), false);
        try supplier.createInvoice(
            address(buyer), _numberHash("INV-003"), FACE, uint64(block.timestamp + 30 days), keccak256("doc-003")
        ) {
            Assert.ok(false, "a suspended company created an invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.NotActiveCompany.selector), "wrong revert");
        }
        registry.setCompanyActive(address(supplier), true);
    }

    function financierFlagFollowsRegistrationAndVerifier() public {
        Assert.ok(registry.isFinancier(address(financier)), "financier should be able to fund");
        Assert.ok(!registry.isFinancier(address(supplier)), "supplier is not a financier");
        try outsider.setFinancierOf(address(supplier), true) {
            Assert.ok(false, "a non-verifier granted the financier role");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(IAccessControl.AccessControlUnauthorizedAccount.selector), "wrong revert");
        }
        registry.setFinancier(address(supplier), true);
        Assert.ok(registry.isFinancier(address(supplier)), "verifier could not grant the role");
        registry.setFinancier(address(supplier), false);
        registry.setCompanyActive(address(financier), false);
        Assert.ok(!registry.isFinancier(address(financier)), "a suspended financier must not fund");
        registry.setCompanyActive(address(financier), true);
    }

    /// @dev Runs last: it verifies the outsider. Document keys are per supplier, so another company that
    ///      registers the same document hash first cannot block the real supplier.
    function documentKeysArePerSupplier() public {
        registry.registerCompany(address(outsider), keccak256("201500321C"), "Other Trading Pte Ltd", false);
        outsider.createInvoice(
            address(buyer), _numberHash("OTHER-1"), FACE, uint64(block.timestamp + 30 days), keccak256("doc-shared")
        );
        uint256 id = _newInvoice("INV-004", "doc-shared");
        Assert.equal(registry.ownerOf(id), address(supplier), "the supplier was blocked by another company");
    }
}
