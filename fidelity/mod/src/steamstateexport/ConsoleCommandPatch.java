package steamstateexport;

import basemod.devcommands.ConsoleCommand;
import com.evacipated.cardcrawl.modthespire.lib.SpirePatch;
import com.evacipated.cardcrawl.modthespire.lib.SpirePostfixPatch;
import com.evacipated.cardcrawl.modthespire.lib.SpirePrefixPatch;
import com.evacipated.cardcrawl.modthespire.lib.SpireReturn;
import com.megacrit.cardcrawl.dungeons.AbstractDungeon;
import com.megacrit.cardcrawl.rooms.AbstractRoom;
import communicationmod.CommandExecutor;
import communicationmod.GameStateListener;
import communicationmod.InvalidCommandException;

import java.util.ArrayList;

public class ConsoleCommandPatch {
    @SpirePatch(clz = CommandExecutor.class, method = "executeCommand", paramtypez = {String.class})
    public static class ExecuteConsolePrefix {
        @SpirePrefixPatch
        public static SpireReturn<Boolean> prefix(String command) throws InvalidCommandException {
            if (command == null) {
                return SpireReturn.Continue();
            }
            String trimmed = command.trim();
            if (trimmed.equalsIgnoreCase("console")) {
                throw new InvalidCommandException("console command requires arguments (e.g. 'console fight Reptomancer')");
            }
            if (trimmed.length() <= 8 || !trimmed.substring(0, 8).equalsIgnoreCase("console ")) {
                return SpireReturn.Continue();
            }
            String rawArgs = trimmed.substring(8).trim();
            if (rawArgs.isEmpty()) {
                throw new InvalidCommandException("console command requires arguments (e.g. 'console fight Reptomancer')");
            }
            String[] tokens = rawArgs.split("\\s+");
            ConsoleCommand.execute(tokens);
            GameStateListener.registerStateChange();
            String sub = tokens[0];
            if (!sub.equalsIgnoreCase("fight") && !sub.equalsIgnoreCase("kill")) {
                AbstractRoom room = AbstractDungeon.getCurrRoom();
                if (room == null || room.phase != AbstractRoom.RoomPhase.COMBAT) {
                    GameStateListener.setTimeout(10);
                }
            }
            return SpireReturn.Return(true);
        }
    }

    @SpirePatch(clz = CommandExecutor.class, method = "getAvailableCommands")
    public static class AvailableCommandsPostfix {
        @SpirePostfixPatch
        public static ArrayList<String> postfix(ArrayList<String> result) {
            if (CommandExecutor.isInDungeon() && !result.contains("console")) {
                result.add("console");
            }
            return result;
        }
    }
}
