// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "remix_tests.sol";
import {IAccessControl} from "@openzeppelin/contracts@5.6.1/access/IAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts@5.6.1/utils/Pausable.sol";
import {InvoiceRegistry} from "contracts/InvoiceRegistry.sol";
import {InvoiceMarket} from "contracts/InvoiceMarket.sol";
import {Fixture} from "contracts/tests/Fixture.sol";

/// @notice Tests run in source order and share state. Invoice 1 goes through the full lifecycle.
contract InvoiceMarketTest is Fixture {
    uint256 private constant CONFIRMED = uint256(InvoiceRegistry.Status.Confirmed);
    uint256 private constant LISTED = uint256(InvoiceRegistry.Status.Listed);
    uint256 private constant FUNDED = uint256(InvoiceRegistry.Status.Funded);
    uint256 private constant REPAID = uint256(InvoiceRegistry.Status.Repaid);

    uint256 private constant FEE = (ASK * FEE_BPS) / 10_000;

    function beforeAll() public {
        _deploy();
        supplier.faucet();
        buyer.faucet();
        financier.faucet();
        _newInvoice("INV-100", "doc-100"); // id 1
        buyer.confirm(1);
        _newInvoice("INV-101", "doc-101"); // id 2, stays Pending
    }

    // ---------------------------------------------------------------- listing

    function onlySupplierCanList() public {
        try financier.list(1, ASK) {
            Assert.ok(false, "a non-supplier listed the invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotSupplier.selector), "wrong revert");
        }
    }

    function askMustBeBelowFaceValue() public {
        try supplier.list(1, FACE) {
            Assert.ok(false, "listed at or above face value");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.InvalidPrice.selector), "wrong revert");
        }
    }

    function unconfirmedInvoiceCannotBeListed() public {
        try supplier.list(2, ASK) {
            Assert.ok(false, "listed an invoice the buyer has not confirmed");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidStatus.selector), "wrong revert");
        }
    }

    function listsConfirmedInvoice() public {
        supplier.list(1, ASK);
        Assert.equal(_status(1), LISTED, "invoice should be Listed");
        (uint256 askPrice, uint16 feeBps,,,, address fin) = market.listings(1);
        Assert.equal(askPrice, ASK, "wrong ask price");
        Assert.equal(uint256(feeBps), uint256(FEE_BPS), "fee not snapshotted");
        Assert.equal(fin, address(0), "financier should be empty");
    }

    // ---------------------------------------------------------------- funding guards

    function buyerCannotFundOwnDebt() public {
        try buyer.fund(1, ASK) {
            Assert.ok(false, "buyer funded its own invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.SelfDealing.selector), "wrong revert");
        }
    }

    function supplierCannotFundOwnInvoice() public {
        try supplier.fund(1, ASK) {
            Assert.ok(false, "supplier funded its own invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.SelfDealing.selector), "wrong revert");
        }
    }

    function unverifiedFinancierCannotFund() public {
        try outsider.fund(1, ASK) {
            Assert.ok(false, "an unverified financier funded");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotActiveCompany.selector), "wrong revert");
        }
    }

    /// @dev Verifies the outsider as an ordinary company: verified, but not a financier.
    function nonFinancierCannotFund() public {
        registry.registerCompany(address(outsider), keccak256("201500321C"), "Other Trading Pte Ltd", false);
        try outsider.fund(1, ASK) {
            Assert.ok(false, "a company without the financier role funded");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotFinancier.selector), "wrong revert");
        }
    }

    function respectsMaxPrice() public {
        try financier.fund(1, ASK - 1) {
            Assert.ok(false, "paid more than maxPrice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.PriceAboveMax.selector), "wrong revert");
        }
    }

    function pauseBlocksFunding() public {
        market.pause();
        try financier.fund(1, ASK) {
            Assert.ok(false, "funded while paused");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(Pausable.EnforcedPause.selector), "wrong revert");
        }
        market.unpause();
    }

    function fundingNeedsAllowance() public {
        try financier.fund(1, ASK) {
            Assert.ok(false, "funded without an allowance");
        } catch {
            Assert.equal(_status(1), LISTED, "status changed after a failed funding");
        }
    }

    // ---------------------------------------------------------------- funding

    function fundsInvoiceAndPaysSupplier() public {
        uint256 supplierBefore = token.balanceOf(address(supplier));
        uint256 financierBefore = token.balanceOf(address(financier));

        financier.approveMarket(ASK);
        financier.fund(1, ASK);

        Assert.equal(_status(1), FUNDED, "invoice should be Funded");
        Assert.equal(registry.ownerOf(1), address(financier), "token should move to the financier");
        Assert.equal(token.balanceOf(address(supplier)), supplierBefore + ASK - FEE, "supplier proceeds wrong");
        Assert.equal(token.balanceOf(TREASURY), FEE, "treasury fee wrong");
        Assert.equal(token.balanceOf(address(financier)), financierBefore - ASK, "financier debit wrong");
        (,,,,, address fin) = market.listings(1);
        Assert.equal(fin, address(financier), "financier not recorded");
    }

    function cannotFundTwice() public {
        financier.approveMarket(ASK);
        try financier.fund(1, ASK) {
            Assert.ok(false, "funded a Funded invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidStatus.selector), "wrong revert");
        }
        financier.approveMarket(0);
    }

    function cannotDefaultBeforeDueDate() public {
        try financier.markDefault(1) {
            Assert.ok(false, "defaulted before the due date");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotOverdue.selector), "wrong revert");
        }
    }

    function onlyHolderCanDefault() public {
        try supplier.markDefault(1) {
            Assert.ok(false, "a non-holder marked default");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotHolder.selector), "wrong revert");
        }
    }

    // ---------------------------------------------------------------- repayment

    function onlyBuyerCanRepay() public {
        try supplier.repay(1) {
            Assert.ok(false, "a non-buyer repaid");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotBuyer.selector), "wrong revert");
        }
    }

    function repaymentWorksWhilePaused() public {
        uint256 financierBefore = token.balanceOf(address(financier));
        market.pause();
        buyer.approveMarket(FACE);
        buyer.repay(1);
        market.unpause();

        Assert.equal(_status(1), REPAID, "invoice should be Repaid");
        Assert.equal(token.balanceOf(address(financier)), financierBefore + FACE, "financier not paid face value");
    }

    function cannotRepayTwice() public {
        buyer.approveMarket(FACE);
        try buyer.repay(1) {
            Assert.ok(false, "repaid a Repaid invoice");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.InvalidStatus.selector), "wrong revert");
        }
        buyer.approveMarket(0);
    }

    function settledInvoiceCannotBeReregistered() public {
        try supplier.createInvoice(
            address(buyer), _numberHash("INV-100"), FACE, uint64(block.timestamp + 30 days), keccak256("doc-100-v2")
        ) {
            Assert.ok(false, "a settled invoice was registered again");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceRegistry.DuplicateInvoice.selector), "wrong revert");
        }
    }

    // ---------------------------------------------------------------- delisting and admin

    function supplierCanDelist() public {
        buyer.confirm(2);
        supplier.list(2, ASK);
        try financier.delist(2) {
            Assert.ok(false, "a non-supplier delisted");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotSupplier.selector), "wrong revert");
        }
        supplier.delist(2);
        Assert.equal(_status(2), CONFIRMED, "delisted invoice should return to Confirmed");
        (uint256 askPrice,,,,,) = market.listings(2);
        Assert.equal(askPrice, uint256(0), "listing not cleared");
    }

    function termsAreFixedAtListing() public {
        uint256 id = _newInvoice("INV-102", "doc-102"); // id 3
        buyer.confirm(id);
        supplier.list(id, ASK);
        market.setFee(100, TREASURY);
        market.setGracePeriod(1 days);

        (, uint16 feeBps, uint64 grace,,,) = market.listings(id);
        Assert.equal(uint256(feeBps), uint256(FEE_BPS), "fee changed after listing");
        Assert.equal(uint256(grace), uint256(0), "grace period changed after listing");

        uint256 treasuryBefore = token.balanceOf(TREASURY);
        financier.approveMarket(ASK);
        financier.fund(id, ASK);
        Assert.equal(token.balanceOf(TREASURY) - treasuryBefore, FEE, "fee not charged at the listed rate");

        market.setFee(FEE_BPS, TREASURY);
        market.setGracePeriod(0);
    }

    function suspendedBuyerBlocksListingAndFunding() public {
        uint256 id = _newInvoice("INV-103", "doc-103"); // id 4
        buyer.confirm(id);
        registry.setCompanyActive(address(buyer), false);
        try supplier.list(id, ASK) {
            Assert.ok(false, "listed an invoice owed by a suspended buyer");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotActiveCompany.selector), "list: wrong revert");
        }
        registry.setCompanyActive(address(buyer), true);
        supplier.list(id, ASK);

        registry.setCompanyActive(address(buyer), false);
        financier.approveMarket(ASK);
        try financier.fund(id, ASK) {
            Assert.ok(false, "funded an invoice owed by a suspended buyer");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotActiveCompany.selector), "fund: wrong revert");
        }
        registry.setCompanyActive(address(buyer), true);
    }

    function suspendedSupplierBlocksFunding() public {
        registry.setCompanyActive(address(supplier), false);
        try financier.fund(4, ASK) {
            Assert.ok(false, "funded an invoice of a suspended supplier");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.NotActiveCompany.selector), "wrong revert");
        }
        registry.setCompanyActive(address(supplier), true);
        financier.fund(4, ASK);
        Assert.equal(_status(4), FUNDED, "funding should work once the supplier is restored");
    }

    function suspendedBuyerCanStillRepay() public {
        registry.setCompanyActive(address(buyer), false);
        buyer.approveMarket(FACE);
        buyer.repay(4);
        Assert.equal(_status(4), REPAID, "a suspended buyer must still be able to repay");
        registry.setCompanyActive(address(buyer), true);
    }

    function feeIsCappedAndAdminOnly() public {
        try market.setFee(501, TREASURY) {
            Assert.ok(false, "fee above MAX_FEE_BPS accepted");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(InvoiceMarket.InvalidInput.selector), "cap: wrong revert");
        }
        try outsider.setFee(0, address(outsider)) {
            Assert.ok(false, "a non-admin changed the fee");
        } catch (bytes memory data) {
            Assert.equal(_sel(data), bytes32(IAccessControl.AccessControlUnauthorizedAccount.selector), "role: wrong revert");
        }
    }
}
