// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts@5.6.1/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts@5.6.1/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts@5.6.1/utils/ReentrancyGuard.sol";
import {IERC20} from "@openzeppelin/contracts@5.6.1/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts@5.6.1/token/ERC20/utils/SafeERC20.sol";
import {InvoiceRegistry} from "./InvoiceRegistry.sol";

/// @title InvoiceMarket
/// @notice Invoice financing (factoring) with one financier per invoice.
/// @dev Flow: the supplier lists a buyer-confirmed invoice at a discount. A verified financier pays the ask
///      price and receives the invoice token. At maturity the buyer pays the face value to the token holder.
///      Pausing stops new listings and funding. Repayment and default marking stay open, so funds never lock.
contract InvoiceMarket is AccessControl, Pausable, ReentrancyGuard {
    using SafeERC20 for IERC20;

    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");

    uint16 public constant MAX_FEE_BPS = 500;
    uint64 public constant MAX_GRACE_PERIOD = 30 days;

    InvoiceRegistry public immutable registry;
    IERC20 public immutable token;

    address public treasury;
    /// @notice Fee and grace period for new listings. Each listing keeps the values it was listed with.
    uint16 public feeBps;
    uint64 public gracePeriod;

    /// @dev feeBps and gracePeriod are copied at listing, so later admin changes cannot alter agreed terms.
    struct Listing {
        uint256 askPrice;
        uint16 feeBps;
        uint64 gracePeriod;
        uint64 listedAt;
        uint64 fundedAt;
        address financier;
    }

    mapping(uint256 => Listing) public listings;

    event InvoiceListed(uint256 indexed tokenId, address indexed supplier, uint256 askPrice, uint256 faceValue);
    event InvoiceDelisted(uint256 indexed tokenId);
    event InvoiceFunded(
        uint256 indexed tokenId, address indexed financier, address indexed supplier, uint256 price, uint256 fee
    );
    event InvoiceRepaid(
        uint256 indexed tokenId, address indexed buyer, address indexed holder, uint256 amount, bool late
    );
    event InvoiceDefaulted(uint256 indexed tokenId, address indexed buyer, address indexed holder);
    event FeeUpdated(uint16 feeBps, address treasury);
    event GracePeriodUpdated(uint64 gracePeriod);

    error InvalidInput();
    error NotSupplier();
    error NotBuyer();
    error NotHolder();
    error NotActiveCompany(address account);
    error NotFinancier(address account);
    error SelfDealing();
    error InvalidPrice();
    error PriceAboveMax(uint256 price, uint256 maxPrice);
    error InvoiceMatured();
    error NotOverdue(uint256 defaultableAt);

    constructor(InvoiceRegistry registry_, IERC20 token_, address treasury_, uint16 feeBps_, uint64 gracePeriod_) {
        if (address(registry_) == address(0) || address(token_) == address(0)) revert InvalidInput();
        registry = registry_;
        token = token_;
        _setFee(feeBps_, treasury_);
        _setGracePeriod(gracePeriod_);
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
        _grantRole(PAUSER_ROLE, msg.sender);
    }

    // ---------------------------------------------------------------- supplier

    /// @notice Offers a confirmed invoice for financing at `askPrice`, which must be below face value.
    function listInvoice(uint256 tokenId, uint256 askPrice) external whenNotPaused {
        InvoiceRegistry.Invoice memory inv = registry.getInvoice(tokenId);
        if (inv.supplier != msg.sender) revert NotSupplier();
        if (!registry.isActiveCompany(msg.sender)) revert NotActiveCompany(msg.sender);
        if (!registry.isActiveCompany(inv.buyer)) revert NotActiveCompany(inv.buyer);
        if (askPrice == 0 || askPrice >= inv.faceValue) revert InvalidPrice();
        if (inv.dueDate <= block.timestamp) revert InvoiceMatured();

        registry.markListed(tokenId);
        listings[tokenId] = Listing({
            askPrice: askPrice,
            feeBps: feeBps,
            gracePeriod: gracePeriod,
            listedAt: uint64(block.timestamp),
            fundedAt: 0,
            financier: address(0)
        });
        emit InvoiceListed(tokenId, msg.sender, askPrice, inv.faceValue);
    }

    /// @notice Withdraws a listed invoice that is not funded yet.
    function delistInvoice(uint256 tokenId) external {
        if (registry.getInvoice(tokenId).supplier != msg.sender) revert NotSupplier();
        registry.markDelisted(tokenId);
        delete listings[tokenId];
        emit InvoiceDelisted(tokenId);
    }

    // ---------------------------------------------------------------- financier

    /// @notice Buys a listed invoice. The caller must approve `askPrice` tSGD to this contract first.
    /// @param maxPrice The most the caller agrees to pay. Protects against a relist at a higher price.
    function fundInvoice(uint256 tokenId, uint256 maxPrice) external whenNotPaused nonReentrant {
        InvoiceRegistry.Invoice memory inv = registry.getInvoice(tokenId);
        Listing storage listing = listings[tokenId];
        if (msg.sender == inv.supplier || msg.sender == inv.buyer) revert SelfDealing();
        if (!registry.isActiveCompany(msg.sender)) revert NotActiveCompany(msg.sender);
        if (!registry.isFinancier(msg.sender)) revert NotFinancier(msg.sender);
        if (!registry.isActiveCompany(inv.supplier)) revert NotActiveCompany(inv.supplier);
        if (!registry.isActiveCompany(inv.buyer)) revert NotActiveCompany(inv.buyer);
        if (inv.dueDate <= block.timestamp) revert InvoiceMatured();
        uint256 price = listing.askPrice;
        if (price > maxPrice) revert PriceAboveMax(price, maxPrice);

        uint256 fee = (price * listing.feeBps) / 10_000;
        listing.financier = msg.sender;
        listing.fundedAt = uint64(block.timestamp);
        registry.markFunded(tokenId, msg.sender); // reverts unless the invoice is Listed

        token.safeTransferFrom(msg.sender, inv.supplier, price - fee);
        if (fee > 0) token.safeTransferFrom(msg.sender, treasury, fee);
        emit InvoiceFunded(tokenId, msg.sender, inv.supplier, price, fee);
    }

    /// @notice Declares a funded invoice in default once the due date and grace period have passed.
    function markDefault(uint256 tokenId) external {
        InvoiceRegistry.Invoice memory inv = registry.getInvoice(tokenId);
        if (registry.ownerOf(tokenId) != msg.sender) revert NotHolder();
        uint256 defaultableAt = uint256(inv.dueDate) + listings[tokenId].gracePeriod;
        if (block.timestamp <= defaultableAt) revert NotOverdue(defaultableAt);
        registry.markDefaulted(tokenId);
        emit InvoiceDefaulted(tokenId, inv.buyer, msg.sender);
    }

    // ---------------------------------------------------------------- buyer

    /// @notice Pays the face value to the current token holder. Open even when paused or in default.
    function repayInvoice(uint256 tokenId) external nonReentrant {
        InvoiceRegistry.Invoice memory inv = registry.getInvoice(tokenId);
        if (msg.sender != inv.buyer) revert NotBuyer();
        address holder = registry.ownerOf(tokenId);
        bool late = block.timestamp > inv.dueDate;
        registry.markRepaid(tokenId); // reverts unless the invoice is Funded or Defaulted

        token.safeTransferFrom(msg.sender, holder, inv.faceValue);
        emit InvoiceRepaid(tokenId, msg.sender, holder, inv.faceValue, late);
    }

    // ---------------------------------------------------------------- admin

    function setFee(uint16 feeBps_, address treasury_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setFee(feeBps_, treasury_);
    }

    function setGracePeriod(uint64 gracePeriod_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setGracePeriod(gracePeriod_);
    }

    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    function _setFee(uint16 feeBps_, address treasury_) private {
        if (feeBps_ > MAX_FEE_BPS || treasury_ == address(0)) revert InvalidInput();
        feeBps = feeBps_;
        treasury = treasury_;
        emit FeeUpdated(feeBps_, treasury_);
    }

    function _setGracePeriod(uint64 gracePeriod_) private {
        if (gracePeriod_ > MAX_GRACE_PERIOD) revert InvalidInput();
        gracePeriod = gracePeriod_;
        emit GracePeriodUpdated(gracePeriod_);
    }
}
