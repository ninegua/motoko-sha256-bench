import Sha256 "mo:sha2/Sha256";
import Debug "mo:core/Debug";
import Array "mo:core/Array";
import Nat "mo:core/Nat";
import Nat8 "mo:core/Nat8";

// Build a deterministic, identical input for every benchmark case.
func makeData(size : Nat) : Blob =
  Array.tabulate<Nat8>(size, func(i) = Nat.toNat8((i * 31 + 7) % 256)).toBlob();

func runCase(name : Text, data : Blob, iters : Nat) {
  // Compute the expected digest before timing (used only for verification).
  let expected : Blob = Sha256.fromBlob(data);

  Debug.print("START " # name);

  var acc : Nat = 0;
  var i : Nat = 0;
  while (i < iters) {
    let h : Blob = Sha256.fromBlob(data);
    acc += h[0].toNat();
    i += 1;
  };

  Debug.print("END " # name # " " # debug_show acc # " " # debug_show expected);
};

let data64 : Blob = makeData(64);
let data1k : Blob = makeData(1024);
let data64k : Blob = makeData(64 * 1024);
let data1m : Blob = makeData(1024 * 1024);

// Each case hashes 64 MiB in total.
runCase("64B", data64, 1_048_576);
runCase("1KiB", data1k, 65_536);
runCase("64KiB", data64k, 1_024);
runCase("1MiB", data1m, 64);
