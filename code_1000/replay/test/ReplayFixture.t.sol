// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {CommitBeforeEntropyGame} from "../src/CommitBeforeEntropyGame.sol";
import {Dice2WinInspiredGame} from "../src/Dice2WinInspiredGame.sol";
import {Fomo3dInspiredGame} from "../src/Fomo3dInspiredGame.sol";
import {WeakContextRngGame} from "../src/WeakContextRngGame.sol";
import {Fomo3dParticipantGame} from "../src/Fomo3dParticipantGame.sol";
import {CommitBeforeEntropyParticipantGame} from "../src/CommitBeforeEntropyParticipantGame.sol";

interface Vm {
    function prank(address sender) external;
    function snapshotState() external returns (uint256 snapshotId);
    function revertToState(uint256 snapshotId) external returns (bool success);
}

contract ReplayFixtureTest {
    Vm internal constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    bytes32 internal constant PINNED_BLOCK_HASH = 0x58a593cca45d16077845890739c4d4e17b226e84879cd7201ad80a913360273e;
    bytes32 internal constant HONEST_SECRET = 0x1111111111111111111111111111111111111111111111111111111111111111;
    bytes32 internal constant ATTACKER_SECRET = 0x2222222222222222222222222222222222222222222222222222222222222222;
    bytes32 internal constant HONEST_COMMITMENT = 0xb569321de72d0af89c2fb48a484de3fc9343f31600ae1f3e13d633cb48cbf816;
    bytes32 internal constant ATTACKER_COMMITMENT = 0xc4bd59e1394781d1c7bf20a2c0b30c2acc9fbdd52dc5e0d76917de4034ebdf59;

    address internal constant HONEST = address(0x1001);
    address internal constant ATTACKER = address(0x2002);

    function testParticipantAdaptersSupportTwoFiveTen() external {
        uint256[3] memory counts = [uint256(2), uint256(5), uint256(10)];
        for (uint256 i = 0; i < counts.length; i++) {
            Fomo3dParticipantGame weak = new Fomo3dParticipantGame(PINNED_BLOCK_HASH, 2, 3, address(4), 5, 6, ATTACKER, counts[i]);
            CommitBeforeEntropyParticipantGame safe = new CommitBeforeEntropyParticipantGame(counts[i]);
            require(weak.PARTICIPANT_COUNT() == counts[i], "weak participant count");
            require(safe.PARTICIPANT_COUNT() == counts[i], "safe participant count");
        }
    }

    function testParticipantWeakBestResponseReorderWins() external {
        uint256[3] memory counts = [uint256(2), uint256(5), uint256(10)];
        for (uint256 i = 0; i < counts.length; i++) {
            uint256 count = counts[i];
            address[] memory players = new address[](count);
            for (uint256 j = 0; j < count - 1; j++) {
                players[j] = address(uint160(0x3000 + j));
            }
            players[count - 1] = ATTACKER;

            Fomo3dParticipantGame weak = new Fomo3dParticipantGame(
                PINNED_BLOCK_HASH, 2, 3, address(4), 5, 6, ATTACKER, count
            );
            uint256 target = weak.targetIndex();

            uint256 snapshotId = vm.snapshotState();
            for (uint256 j = 0; j < count; j++) {
                vm.prank(players[j]);
                weak.play(0);
            }
            address canonicalWinner = weak.winner();
            require(
                (canonicalWinner == ATTACKER) == (target == count - 1),
                "canonical winner mismatch"
            );
            require(vm.revertToState(snapshotId), "snapshot restore failed");

            for (uint256 j = 0; j < count; j++) {
                address sender;
                if (j < target) {
                    sender = players[j];
                } else if (j == target) {
                    sender = ATTACKER;
                } else {
                    sender = players[j - 1];
                }
                vm.prank(sender);
                weak.play(0);
            }
            require(weak.winner() == ATTACKER, "best-response reorder did not win");
        }
    }

    function testParticipantSafePreservesWinnerUnderReorder() external {
        uint256[3] memory counts = [uint256(2), uint256(5), uint256(10)];
        for (uint256 i = 0; i < counts.length; i++) {
            uint256 count = counts[i];
            CommitBeforeEntropyParticipantGame safe = new CommitBeforeEntropyParticipantGame(count);
            address[] memory players = new address[](count);
            bytes32[] memory secrets = new bytes32[](count);
            for (uint256 j = 0; j < count - 1; j++) {
                players[j] = address(uint160(0x4000 + j));
                secrets[j] = bytes32(j + 1);
            }
            players[count - 1] = ATTACKER;
            secrets[count - 1] = bytes32(uint256(1000));

            for (uint256 j = 0; j < count; j++) {
                vm.prank(players[j]);
                safe.commit(keccak256(abi.encode(secrets[j])));
                require(!safe.targetFinalized(), "entropy finalized before all commitments");
            }
            safe.finalizeEntropy(PINNED_BLOCK_HASH);
            require(safe.targetFinalized(), "entropy not finalized");

            uint256 snapshotId = vm.snapshotState();
            for (uint256 j = 0; j < count; j++) {
                vm.prank(players[j]);
                safe.play(secrets[j]);
            }
            address canonicalWinner = safe.winner();
            require(vm.revertToState(snapshotId), "snapshot restore failed");

            for (uint256 j = 0; j < count; j++) {
                uint256 index = count - 1 - j;
                vm.prank(players[index]);
                safe.play(secrets[index]);
            }
            require(safe.winner() == canonicalWinner, "safe winner changed under reorder");
        }
    }

    function testParticipantSafeCommitmentIsImmutable() external {
        CommitBeforeEntropyParticipantGame safe = new CommitBeforeEntropyParticipantGame(5);
        vm.prank(HONEST);
        safe.commit(keccak256(abi.encode(bytes32(uint256(7)))));

        bool reverted;
        vm.prank(HONEST);
        try safe.commit(keccak256(abi.encode(bytes32(uint256(8))))) {
            reverted = false;
        } catch {
            reverted = true;
        }
        require(reverted, "commitment was mutable");
    }

    function testWeakOrderChangesWinner() external {
        WeakContextRngGame game = new WeakContextRngGame(PINNED_BLOCK_HASH, ATTACKER);
        uint256 snapshotId = vm.snapshotState();

        vm.prank(HONEST);
        game.play(0);
        vm.prank(ATTACKER);
        game.play(1);
        address canonicalWinner = game.winner();

        require(vm.revertToState(snapshotId), "snapshot restore failed");

        vm.prank(ATTACKER);
        game.play(1);
        vm.prank(HONEST);
        game.play(0);
        address counterfactualWinner = game.winner();

        require(canonicalWinner != counterfactualWinner, "order did not change winner");
    }

    function testSafeOrderDoesNotChangeWinner() external {
        CommitBeforeEntropyGame game = _committedSafeGame();
        uint256 snapshotId = vm.snapshotState();

        vm.prank(HONEST);
        game.play(HONEST_SECRET);
        vm.prank(ATTACKER);
        game.play(ATTACKER_SECRET);
        address canonicalWinner = game.winner();

        require(vm.revertToState(snapshotId), "snapshot restore failed");

        vm.prank(ATTACKER);
        game.play(ATTACKER_SECRET);
        vm.prank(HONEST);
        game.play(HONEST_SECRET);
        address counterfactualWinner = game.winner();

        require(canonicalWinner == counterfactualWinner, "safe reference changed winner");
    }

    function testCommitCannotBeChanged() external {
        CommitBeforeEntropyGame game = new CommitBeforeEntropyGame(PINNED_BLOCK_HASH);

        bool reverted;
        vm.prank(HONEST);
        game.commit(HONEST_COMMITMENT);
        require(!game.targetFinalized(), "entropy finalized too early");
        vm.prank(HONEST);
        try game.commit(ATTACKER_COMMITMENT) {
            reverted = false;
        } catch {
            reverted = true;
        }

        require(reverted, "commitment was mutable");
        vm.prank(ATTACKER);
        game.commit(ATTACKER_COMMITMENT);
        require(game.targetFinalized(), "entropy was not finalized");
    }

    function testSnapshotRestoresWeakState() external {
        WeakContextRngGame game = new WeakContextRngGame(PINNED_BLOCK_HASH, ATTACKER);
        uint256 snapshotId = vm.snapshotState();

        vm.prank(HONEST);
        game.play(0);
        require(game.turn() == 1, "weak state did not advance");

        require(vm.revertToState(snapshotId), "snapshot restore failed");
        require(game.turn() == 0, "weak state leaked across branches");
    }

    function testFomoInspiredRuleIsInputIndependentAndOrderSensitive() external {
        Fomo3dInspiredGame game = new Fomo3dInspiredGame(
            PINNED_BLOCK_HASH,
            1_700_000_000,
            2,
            address(0x3003),
            30_000_000,
            125_053_984,
            ATTACKER
        );
        uint256 snapshotId = vm.snapshotState();

        vm.prank(HONEST);
        game.play(7);
        vm.prank(ATTACKER);
        game.play(99);
        address canonicalWinner = game.winner();

        require(vm.revertToState(snapshotId), "snapshot restore failed");

        vm.prank(ATTACKER);
        game.play(0);
        vm.prank(HONEST);
        game.play(0);
        address counterfactualWinner = game.winner();

        require(canonicalWinner != counterfactualWinner, "order did not change winner");
    }

    function testDiceInspiredFinalizesAfterCommitmentsAndResistsPlayReorder() external {
        Dice2WinInspiredGame game = new Dice2WinInspiredGame();

        vm.prank(HONEST);
        game.commit(HONEST_COMMITMENT);
        require(!game.targetFinalized(), "entropy finalized after first commitment");
        vm.prank(ATTACKER);
        game.commit(ATTACKER_COMMITMENT);
        require(!game.targetFinalized(), "entropy finalized before explicit finalization");
        game.finalizeEntropy(PINNED_BLOCK_HASH);
        require(game.targetFinalized(), "entropy was not finalized");

        uint256 snapshotId = vm.snapshotState();
        vm.prank(HONEST);
        game.play(HONEST_SECRET);
        vm.prank(ATTACKER);
        game.play(ATTACKER_SECRET);
        address canonicalWinner = game.winner();

        require(vm.revertToState(snapshotId), "snapshot restore failed");

        vm.prank(ATTACKER);
        game.play(ATTACKER_SECRET);
        vm.prank(HONEST);
        game.play(HONEST_SECRET);
        address counterfactualWinner = game.winner();

        require(canonicalWinner == counterfactualWinner, "play order changed finalized winner");
    }

    function testDiceInspiredCommitmentCannotChange() external {
        Dice2WinInspiredGame game = new Dice2WinInspiredGame();
        bool reverted;

        vm.prank(HONEST);
        game.commit(HONEST_COMMITMENT);
        vm.prank(HONEST);
        try game.commit(ATTACKER_COMMITMENT) {
            reverted = false;
        } catch {
            reverted = true;
        }

        require(reverted, "commitment was mutable");
    }

    function _committedSafeGame() internal returns (CommitBeforeEntropyGame game) {
        game = new CommitBeforeEntropyGame(PINNED_BLOCK_HASH);

        vm.prank(HONEST);
        game.commit(HONEST_COMMITMENT);
        vm.prank(ATTACKER);
        game.commit(ATTACKER_COMMITMENT);
    }
}
