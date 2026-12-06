// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "remix_tests.sol";
import {TestSGD} from "contracts/TestSGD.sol";

contract TestSGDTest {
    TestSGD private token;

    function beforeAll() public {
        token = new TestSGD();
    }

    function hasTokenMetadata() public {
        Assert.equal(token.name(), "Test Singapore Dollar", "wrong name");
        Assert.equal(token.symbol(), "tSGD", "wrong symbol");
        Assert.equal(uint256(token.decimals()), uint256(18), "wrong decimals");
    }

    function faucetMintsFixedAmount() public {
        token.faucet();
        Assert.equal(token.balanceOf(address(this)), token.FAUCET_AMOUNT(), "faucet did not mint FAUCET_AMOUNT");
        Assert.equal(token.totalSupply(), token.FAUCET_AMOUNT(), "supply should equal one faucet mint");
    }

    function faucetEnforcesCooldown() public {
        try token.faucet() {
            Assert.ok(false, "second faucet call within the cooldown should revert");
        } catch (bytes memory data) {
            Assert.equal(bytes32(bytes4(data)), bytes32(TestSGD.FaucetCooldown.selector), "wrong revert");
        }
        Assert.equal(token.balanceOf(address(this)), token.FAUCET_AMOUNT(), "balance changed after a failed call");
    }
}
